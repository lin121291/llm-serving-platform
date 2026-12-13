# 設定檔。測試時用 ENV_FILE=/dev/null 避免讀到真實設定。
ENV_FILE ?= .env
-include $(ENV_FILE)

ENV ?= local
CLUSTER_LOCAL := llm-local
CLUSTER_DEV := llm-dev
PROMETHEUS_IMAGE := prom/prometheus:v3.17.0

# 使用 repo 內的 kubeconfig，不讀也不改 ~/.kube/config。
override KUBECONFIG := $(CURDIR)/.kube/config
export KUBECONFIG
export GCP_PROJECT GCP_ZONE GPU_NODE_HOURLY_USD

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

.PHONY: cluster-local up down test print-kubeconfig

cluster-local: ## 建立本機 kind 叢集（已存在則略過）
	@mkdir -p .kube
	@kind get clusters | grep -qx $(CLUSTER_LOCAL) || kind create cluster --name $(CLUSTER_LOCAL) --wait 120s

up: ## 部署所有元件
	$(HELMFILE) sync

ifeq ($(ENV),local)
down: ## 刪除本機叢集
	kind delete cluster --name $(CLUSTER_LOCAL)
endif

test: ## 執行所有測試
	uv run pytest
	docker run --rm -v $(CURDIR)/observability:/observability -w /observability/tests \
	  --entrypoint promtool $(PROMETHEUS_IMAGE) test rules llm_test.yaml

print-kubeconfig:
	@echo $(KUBECONFIG)
