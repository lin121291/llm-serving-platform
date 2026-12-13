# 設定檔。測試時用 ENV_FILE=/dev/null 避免讀到真實設定。
ENV_FILE ?= .env
-include $(ENV_FILE)

ENV ?= local
# 部署的模型數量，1 或 2
MODELS ?= 1
# GPU driver 的安裝方式：gke 或 operator，見 docs/gpu-driver.md
GPU_DRIVER ?= gke
GPU_DRIVER_VERSION ?= 580.196.11
CLUSTER_LOCAL := llm-local
CLUSTER_DEV := llm-dev
PROMETHEUS_IMAGE := prom/prometheus:v3.17.0

# 使用 repo 內的 kubeconfig，不讀也不改 ~/.kube/config。
override KUBECONFIG := $(CURDIR)/.kube/config
export KUBECONFIG
export GCP_PROJECT GCP_ZONE GPU_NODE_HOURLY_USD MODELS GPU_DRIVER GPU_DRIVER_VERSION

$(if $(filter $(GPU_DRIVER),gke operator),,$(error GPU_DRIVER 只能是 gke 或 operator，目前是 $(GPU_DRIVER)))

ifeq ($(ENV),local)
  CTX := kind-$(CLUSTER_LOCAL)
else ifeq ($(ENV),dev)
  $(foreach v,GCP_PROJECT GCP_ZONE GPU_NODE_HOURLY_USD,\
    $(if $($(v)),,$(error ENV=dev 需要設定 $(v)，請參考 .env.example)))
  CTX := gke_$(GCP_PROJECT)_$(GCP_ZONE)_$(CLUSTER_DEV)
else
  $(error ENV 只能是 local 或 dev，目前是 $(ENV))
endif

HELMFILE := helmfile -f deploy/helmfile.yaml.gotmpl --kube-context $(CTX) -e $(ENV)

LLMDBENCH_VERSION := v1.0.5
LLMDBENCH_DIR := $(CURDIR)/.tools/llm-d-benchmark

.PHONY: cluster-local up down bench-tools bench infra-validate infra-plan infra-apply infra-destroy preflight test print-kubeconfig

cluster-local: ## 建立本機 kind 叢集（已存在則略過）
	@mkdir -p .kube
	@kind get clusters | grep -qx $(CLUSTER_LOCAL) || kind create cluster --name $(CLUSTER_LOCAL) --wait 120s

ifeq ($(ENV),local)
up: ## 部署所有元件
	$(HELMFILE) sync

down: ## 刪除環境
	kind delete cluster --name $(CLUSTER_LOCAL)
else
up: ## 會產生費用
	scripts/preflight.sh
	$(MAKE) infra-apply ENV=dev
	@mkdir -p .kube
	gcloud container clusters get-credentials $(CLUSTER_DEV) --zone $(GCP_ZONE) --project $(GCP_PROJECT)
	$(HELMFILE) sync

down:
	-$(HELMFILE) destroy
	$(MAKE) infra-destroy ENV=dev
	scripts/check-leftovers.sh
endif

bench-tools: ## 安裝固定版本的 llm-d-benchmark
	@test -d $(LLMDBENCH_DIR) || git -c advice.detachedHead=false clone -q --depth 1 -b $(LLMDBENCH_VERSION) https://github.com/llm-d/llm-d-benchmark $(LLMDBENCH_DIR)
	cd $(LLMDBENCH_DIR) && uv venv -q --allow-existing --python 3.14 .venv && uv pip install -q --python .venv -e .

bench: ## 執行一次壓測：make bench EXP=compare MNS=32 RUN=1
	CTX=$(CTX) LLMDBENCH_DIR=$(LLMDBENCH_DIR) PRICE_CHECKED_ON=$(PRICE_CHECKED_ON) benchmark/run.sh $(EXP) $(MNS) $(RUN)

infra-validate: ## 檢查 Terraform 與 Terragrunt 設定，不連線到 GCP
	terraform fmt -check -recursive infra/modules
	terragrunt hcl fmt --check --working-dir infra/live
	GCP_PROJECT=validate-only GCP_ZONE=asia-east1-a terragrunt hcl validate --working-dir infra/live
	uv run pytest -q tests/test_infra.py

# prod 只有設定，沒有任何指令會套用它
TERRAGRUNT_DEV = $(if $(filter dev,$(ENV)),,$(error 基礎設施指令需要 ENV=dev))terragrunt run --all --non-interactive --working-dir infra/live/dev

preflight: ## 檢查上 GKE 前的本機工具與登入狀態，不會建立資源
	scripts/preflight.sh

infra-plan:
	$(TERRAGRUNT_DEV) --backend-bootstrap -- plan

infra-apply: ## 會產生費用
	$(TERRAGRUNT_DEV) --backend-bootstrap -- apply

infra-destroy:
	$(TERRAGRUNT_DEV) -- destroy

test: ## 執行所有測試
	uv run pytest
	docker run --rm -v $(CURDIR)/observability:/observability -w /observability/tests \
	  --entrypoint promtool $(PROMETHEUS_IMAGE) test rules llm_test.yaml

print-kubeconfig:
	@echo $(KUBECONFIG)
