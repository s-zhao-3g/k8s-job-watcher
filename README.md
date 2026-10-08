# k8s-job-watcher

监控 Kubernetes 命名空间内的 Job，当 Job 失败时通过飞书机器人 Webhook 发送告警卡片（红色标题），内容包括：

- 命名空间
- Job 名称
- 所属 CronJob（非 CronJob 触发时会注明）
- 失败时间
- 失败原因

## 工作原理

程序通过 Kubernetes Watch API 持续监听命名空间内的 Job 事件，当检测到 Job 的 `Failed` condition 为 `True` 时，从 `ownerReferences` 解析出所属 CronJob 并推送飞书告警。按 Job UID 去重，避免重复告警；Watch 断流后自动重连。

## 配置

通过环境变量配置：

| 环境变量 | 说明 | 必填 |
| --- | --- | --- |
| `FEISHU_WEBHOOK_URL` | 飞书机器人 Webhook 地址 | 是 |
| `FEISHU_WEBHOOK_SIGNATURE` | 飞书机器人签名校验密钥；设置为非空值时发送时间戳和签名，未设置或为空时不签名 | 否 |
| `NAMESPACE` | 要监控的命名空间。集群内运行时默认取 Pod 所在命名空间 | 否 |

集群内运行时自动加载 in-cluster 配置；本地运行时回退到 `~/.kube/config`。

如果飞书机器人开启了签名校验，将其提供的密钥填入 `FEISHU_WEBHOOK_SIGNATURE`（不是预先计算的签名）；程序会在每次发送告警时按[飞书签名校验规则](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot)生成签名。未配置该变量时保持原有发送行为。

## 本地运行

需要 [uv](https://docs.astral.sh/uv/)：

```bash
uv sync
FEISHU_WEBHOOK_URL='https://open.feishu.cn/open-apis/bot/v2/hook/xxx' \
NAMESPACE=test \
uv run python main.py
```

## 构建镜像

```bash
docker build -t <your-registry>/k8s-job-watcher:latest .
docker push <your-registry>/k8s-job-watcher:latest
```

## 部署到 K8s

`deploy.yaml` 包含 ServiceAccount、Role/RoleBinding（jobs 的 get/list/watch 权限）和 Deployment，默认部署到 `test` 命名空间。按需修改命名空间和镜像地址后：

```bash
kubectl apply -f deploy.yaml
```

## 测试

在被监控的命名空间内创建一个必然失败的 Job：

```bash
kubectl create job fail-test -n test --image=busybox -- sh -c 'exit 1'
```

Job 重试耗尽（`BackoffLimitExceeded`）后，飞书群内会收到告警卡片。测试完成后清理：

```bash
kubectl delete job fail-test -n test
```

## 项目结构

```
main.py         # 入口：监听 Job 事件并发送飞书告警
pyproject.toml  # uv 项目配置
Dockerfile      # 基于官方 uv 镜像构建
deploy.yaml     # ServiceAccount + RBAC + Deployment
```
