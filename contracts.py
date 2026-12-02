"""Normalize interface declarations and compare consumers with their providers."""
from urllib.parse import parse_qsl, urlsplit


def interfaces(value):
    if not isinstance(value, list) or len(value) > 12:
        raise ValueError("每项任务最多声明 12 个接口")
    result = []
    for spec in value:
        if not isinstance(spec, dict):
            raise ValueError("接口约定需要对象")
        role = spec.get("role")
        key = spec.get("key", "")
        path = spec.get("path", "")
        method = str(spec.get("method", "")).upper()
        fields = spec.get("fields", {})
        status = spec.get("status", 200)
        errors = spec.get("errors", [])
        if (role not in ("consume", "provide") or not isinstance(key, str) or not 0 < len(key.strip()) <= 100
                or not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or "#" in path
                or not path.isprintable() or len(path) > 500
                or method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
                or type(status) is not int or not 100 <= status < 400
                or not isinstance(errors, list) or len(errors) > 32
                or any(type(code) is not int or not 400 <= code < 600 for code in errors)):
            raise ValueError("请检查接口名称、方向、方法、路径与 HTTP 状态码")
        if (not isinstance(fields, dict) or len(fields) > 80 or any(
                not name.strip() or len(name) > 120 or kind not in
                ("string", "number", "integer", "boolean", "array", "object", "null") for name, kind in fields.items())):
            raise ValueError("请检查响应字段名称与 JSON 类型")
        result.append(dict(key=key.strip(), role=role, method=method, path=path, status=status,
                           fields=fields, errors=sorted(set(errors))))
    return result


def endpoint(path):
    parts = urlsplit(path)
    return parts.path, sorted(parse_qsl(parts.query, keep_blank_values=True))


def compare(items):
    providers = [(i, s) for i in items for s in i.get("interfaces", []) if s["role"] == "provide"]
    issues = []
    for item in items:
        for need in item.get("interfaces", []):
            if need["role"] != "consume":
                continue
            peers = [(other, offer) for other, offer in providers if other["id"] != item["id"] and
                     (offer["key"].casefold() == need["key"].casefold() or (offer["method"] == need["method"]
                      and endpoint(offer["path"]) == endpoint(need["path"])))]
            if not peers and any(other["id"] != item["id"] for other, _ in providers):
                issues.append(dict(items=[item["id"]], interface=need["key"], detail="未匹配到提供方，请核对接口名与路径"))
            for other, offer in peers:
                prefix = f"{item['title']}需要，{other['title']}提供"
                diffs = []
                for field, label in (("method", "方法"), ("path", "路径"), ("status", "成功状态")):
                    equal = endpoint(need[field]) == endpoint(offer[field]) if field == "path" else need[field] == offer[field]
                    if not equal:
                        diffs.append(f"{label} {need[field]} / {offer[field]}")
                for name, kind in need["fields"].items():
                    actual = offer["fields"].get(name)
                    if kind != actual and (kind, actual) != ("number", "integer"):
                        diffs.append(f"响应字段 {name} {kind} / {actual or '缺失'}")
                extra = set(offer["errors"]) - set(need["errors"])
                if extra:
                    diffs.append("调用方未声明处理错误状态 " + ", ".join(map(str, sorted(extra))))
                if diffs:
                    issues.append(dict(items=[item["id"], other["id"]], interface=need["key"],
                                       detail=prefix + " · " + "；".join(diffs)))
    return issues
