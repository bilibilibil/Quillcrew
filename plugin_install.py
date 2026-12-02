"""Install a trusted local protocol-v1 adapter bundle without executing its contents."""
from io import BytesIO
import json
from pathlib import Path
import re
import stat
import tempfile
import zipfile


MAX_PACKAGE = 8 * 1024 * 1024
MAX_EXPANDED = 32 * 1024 * 1024


def capabilities(manifest):
    defaults = {"connectionTest": "none", "cancel": False, "resume": False, "quotaReport": False}
    supplied = manifest.get("capabilities", {})
    if not isinstance(supplied, dict) or supplied.keys() - defaults.keys():
        raise ValueError("Harness 能力声明无效")
    result = defaults | supplied
    if result["connectionTest"] not in ("none", "session", "receipt") or any(
            type(result[key]) is not bool for key in ("cancel", "resume", "quotaReport")):
        raise ValueError("Harness 能力声明类型无效")
    return result


def model_id(value):
    if not isinstance(value, str):
        raise ValueError("请填写模型 ID")
    value = value.strip()
    if not value or len(value) > 120 or not value.isprintable() or value.startswith("-"):
        raise ValueError("模型 ID 需为 1 至 120 个可显示字符，不能以减号开头")
    return value


def parts(name):
    fields = name.rstrip("/").split("/")
    if ("\\" in name or ":" in name or not name.isprintable() or
            any(not field or field in (".", "..") for field in fields)):
        raise ValueError("插件包含无效文件路径")
    return fields


def install(raw, root, bundled):
    if not raw or len(raw) > MAX_PACKAGE:
        raise ValueError("请选择 8 MiB 以内的插件 ZIP")
    root.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive, tempfile.TemporaryDirectory(dir=root.parent) as tmp:
            folder = Path(tmp)
            entries = archive.infolist()
            if len(entries) > 512 or sum(e.file_size for e in entries) > MAX_EXPANDED:
                raise ValueError("解包后最多 32 MiB、512 个条目")
            for info in entries:
                names = parts(info.filename)
                if "__MACOSX" in names or names[-1] == ".DS_Store":
                    continue
                mode = stat.S_IFMT(info.external_attr >> 16)
                if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or info.flag_bits & 1:
                    raise ValueError("插件包不能包含链接、特殊文件或加密文件")
                target = folder.joinpath(*names)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as output:
                        output.write(archive.read(info))
            if not (folder / "plugin.json").is_file():
                children = list(folder.iterdir())
                if len(children) != 1 or not children[0].is_dir():
                    raise ValueError("插件包需包含 plugin.json 和 Python 入口")
                folder = children[0]
            manifest = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("plugin.json 应为对象")
            key, name, entry = (manifest.get(k) for k in ("id", "name", "entry"))
            if (type(manifest.get("protocol")) is not int or manifest["protocol"] != 1 or
                    not isinstance(key, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", key) or
                    not isinstance(name, str) or not 0 < len(name.strip()) <= 80 or not isinstance(entry, str)):
                raise ValueError("请检查清单中的 protocol、id、name 和 entry")
            script = folder.joinpath(*parts(entry))
            if script.suffix != ".py" or not script.is_file():
                raise ValueError("找不到清单指定的 Python 入口")
            try:
                compile(script.read_bytes(), entry, "exec")
            except (ValueError, SyntaxError) as exc:
                raise ValueError("插件 Python 入口存在语法或编码错误") from exc
            capabilities(manifest)
            models = manifest.get("models", [])
            if not isinstance(models, list) or any(model_id(value) != value for value in models):
                raise ValueError("清单中的 models 应为模型 ID 列表")
            if (bundled / key).exists() or (root / key).exists():
                raise ValueError("同名插件已安装，请选择其他插件 ID")
            folder.rename(root / key)
            return {"id": key, "name": name.strip()}
    except (OSError, RuntimeError, zipfile.BadZipFile, UnicodeError) as exc:
        raise ValueError("插件包无法读取或安装，请检查 ZIP 文件及清单") from exc
