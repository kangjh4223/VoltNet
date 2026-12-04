"""kNN 판정 모델 파일 읽기 (파일 읽기라 analysis/ 밖에 둠).

thresholds.json 의 "classifier": "knn" 이면 load_config 가 부른다.
- cfg["_knn_model"] : 모델 (판정에 씀. 세션 config_json 에는 저장하지 않음 = storage 가 빼고 저장)
- cfg["knn"]["model_sha256"] : 모델 파일 해시 (세션 config_json 에 남아 어떤 모델로 판정했는지 재현 가능)
모델 파일이 없거나 깨졌으면 규칙 판정으로 돌아가고 cfg["knn"]["error"] 에 이유를 남긴다.
"""
import hashlib
import json
import os
import sys

MODEL_KEY = "_knn_model"


def model_path(cfg, config_dir):
    p = (cfg.get("knn") or {}).get("model") or "knn_model.json"
    return p if os.path.isabs(p) else os.path.join(config_dir, p)


def attach(cfg, config_dir):
    """cfg 에 모델을 붙인다 (제자리 수정). 환경변수 NETDIAG_CLASSIFIER=rules|knn 이면 설정 파일 값 대신 그것."""
    env = os.environ.get("NETDIAG_CLASSIFIER")
    if env in ("rules", "knn"):
        cfg["classifier"] = env
    if cfg.get("classifier") != "knn":
        return cfg
    knn = dict(cfg.get("knn") or {})
    path = model_path(cfg, config_dir)
    try:
        with open(path, "rb") as f:
            raw = f.read()
        model = json.loads(raw.decode("utf-8"))
        model["step_label"] = {int(s): li for s, li in model["step_label"].items()}
        knn["model_sha256"] = hashlib.sha256(raw).hexdigest()
        knn.pop("error", None)
        cfg[MODEL_KEY] = model
    except (OSError, ValueError, KeyError) as e:
        knn["error"] = f"모델 파일을 읽지 못해 규칙 판정으로 돌아감: {e}"
        cfg["classifier"] = "rules"
        print(f"[netdiag] {knn['error']}", file=sys.stderr)
    cfg["knn"] = knn
    return cfg


def strip(cfg):
    """세션에 저장할 설정 (모델 본체는 빼고 해시만)."""
    return {k: v for k, v in cfg.items() if k != MODEL_KEY}
