import base64
import hashlib
import hmac
import logging
import os
import time

import requests
from kubernetes import client, config, watch

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("job-watcher")

FEISHU_WEBHOOK_URL = os.environ["FEISHU_WEBHOOK_URL"]
FEISHU_WEBHOOK_SIGNATURE = os.environ.get("FEISHU_WEBHOOK_SIGNATURE")

NAMESPACE_FILE = "/var/run/secrets/kubernetes.io/serviceaccount/namespace"


def get_namespace() -> str:
    ns = os.environ.get("NAMESPACE")
    if ns:
        return ns
    if os.path.exists(NAMESPACE_FILE):
        with open(NAMESPACE_FILE) as f:
            return f.read().strip()
    return "default"


def get_cronjob_name(job) -> str:
    for ref in job.metadata.owner_references or []:
        if ref.kind == "CronJob":
            return ref.name
    return "无（非 CronJob 触发）"


def get_failed_condition(job):
    for cond in (job.status.conditions or []):
        if cond.type == "Failed" and cond.status == "True":
            return cond
    return None


def fill_signature(payload: dict) -> None:
    if not FEISHU_WEBHOOK_SIGNATURE:
        return

    timestamp = str(int(time.time()))
    string_to_sign = f"{timestamp}\n{FEISHU_WEBHOOK_SIGNATURE}"
    signature = hmac.new(
        string_to_sign.encode("utf-8"), b"", digestmod=hashlib.sha256
    ).digest()
    payload["timestamp"] = timestamp
    payload["sign"] = base64.b64encode(signature).decode("utf-8")


def send_feishu_alert(namespace: str, job_name: str, cronjob: str, failed_at: str, reason: str):
    card = {
        "header": {
            "title": {"tag": "plain_text", "content": "🚨 K8s Job 失败告警"},
            "template": "red",
        },
        "elements": [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": (
                        f"**命名空间:** {namespace}\n"
                        f"**Job 名称:** {job_name}\n"
                        f"**所属 CronJob:** {cronjob}\n"
                        f"**失败时间:** {failed_at}\n"
                        f"**失败原因:** {reason}"
                    ),
                },
            }
        ],
    }
    payload = {"msg_type": "interactive", "card": card}
    fill_signature(payload)

    resp = requests.post(
        FEISHU_WEBHOOK_URL,
        json=payload,
        timeout=10,
    )
    resp.raise_for_status()
    log.info("Sent Feishu alert for job %s: %s", job_name, resp.text)


def watch_jobs(namespace: str):
    batch = client.BatchV1Api()
    alerted: set[str] = set()
    w = watch.Watch()

    while True:
        try:
            for event in w.stream(
                batch.list_namespaced_job, namespace=namespace, timeout_seconds=300
            ):
                job = event["object"]
                uid = job.metadata.uid
                if uid in alerted:
                    continue
                cond = get_failed_condition(job)
                if cond is None:
                    continue
                alerted.add(uid)
                failed_at = (
                    cond.last_transition_time.strftime("%Y-%m-%d %H:%M:%S %Z")
                    if cond.last_transition_time
                    else "未知"
                )
                reason = cond.reason or cond.message or "未知"
                log.warning("Job %s failed at %s", job.metadata.name, failed_at)
                send_feishu_alert(
                    namespace, job.metadata.name, get_cronjob_name(job), failed_at, reason
                )
        except Exception:
            log.exception("Watch stream error, retrying in 5s")
            time.sleep(5)


def main():
    try:
        config.load_incluster_config()
        log.info("Loaded in-cluster config")
    except config.ConfigException:
        config.load_kube_config()
        log.info("Loaded local kubeconfig")

    namespace = get_namespace()
    log.info("Watching jobs in namespace %s", namespace)
    watch_jobs(namespace)


if __name__ == "__main__":
    main()
