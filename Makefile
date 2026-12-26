# 設定檔。測試時用 ENV_FILE=/dev/null 避免讀到真實設定。
ENV_FILE ?= .env
-include $(ENV_FILE)

ENV ?= local
# 部署的模型數量，1 或 2
MODELS ?= 1
# GPU node 的機型，需為 4 vCPU、一張 NVIDIA GPU
GPU_INSTANCE_TYPE ?= g6.xlarge
# GPU node 上限，1 或 2。每台需要 4 vCPU 的 spot 配額
GPU_MAX_NODES ?= 2
# GPU driver 的安裝方式：aws 或 operator，見 docs/gpu-driver.md
GPU_DRIVER ?= aws
GPU_DRIVER_VERSION ?= 580.196.11
CLUSTER_LOCAL := llm-local
CLUSTER_DEV := llm-dev
PROMETHEUS_IMAGE := prom/prometheus:v3.17.0

# 使用 repo 內的 kubeconfig，不讀也不改 ~/.kube/config。
override KUBECONFIG := $(CURDIR)/.kube/config
export KUBECONFIG
# 區域是可用區去掉最後一個字母，例如 us-west-2d -> us-west-2
AWS_REGION := $(shell echo '$(AWS_ZONE)' | sed 's/[a-z]$$//')
export AWS_ACCOUNT_ID AWS_ZONE AWS_REGION AWS_EXTRA_GPU_ZONES GPU_NODE_HOURLY_USD GPU_MAX_NODES GPU_INSTANCE_TYPE MODELS GPU_DRIVER GPU_DRIVER_VERSION
# 空字串會被 aws CLI 當成 profile 名稱，有設定才匯出
ifneq ($(AWS_PROFILE),)
export AWS_PROFILE
endif

$(if $(filter $(GPU_DRIVER),aws operator),,$(error GPU_DRIVER 只能是 aws 或 operator，目前是 $(GPU_DRIVER)))
$(if $(filter $(GPU_MAX_NODES),1 2),,$(error GPU_MAX_NODES 只能是 1 或 2，目前是 $(GPU_MAX_NODES)))

ifeq ($(ENV),local)
  CTX := kind-$(CLUSTER_LOCAL)
else ifeq ($(ENV),dev)
  $(foreach v,AWS_ACCOUNT_ID AWS_ZONE GPU_NODE_HOURLY_USD,\
    $(if $($(v)),,$(error ENV=dev 需要設定 $(v)，請參考 .env.example)))
  $(if $(filter 1-2,$(GPU_MAX_NODES)-$(MODELS)),$(error MODELS=2 需要 GPU_MAX_NODES=2))
  CTX := arn:aws:eks:$(AWS_REGION):$(AWS_ACCOUNT_ID):cluster/$(CLUSTER_DEV)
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
	aws eks update-kubeconfig --name $(CLUSTER_DEV) --region $(AWS_REGION)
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

infra-validate: ## 檢查 Terraform 與 Terragrunt 設定，不連線到 AWS
	terraform fmt -check -recursive infra/modules
	terragrunt hcl fmt --check --working-dir infra/live
	AWS_ACCOUNT_ID=000000000000 AWS_ZONE=us-west-2d terragrunt hcl validate --working-dir infra/live
	uv run pytest -q tests/test_infra.py

# prod 只有設定，沒有任何指令會套用它
TERRAGRUNT_DEV = $(if $(filter dev,$(ENV)),,$(error 基礎設施指令需要 ENV=dev))terragrunt run --all --non-interactive --working-dir infra/live/dev

preflight: ## 檢查上 EKS 前的本機工具、登入狀態與 GPU 配額，不會建立資源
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
