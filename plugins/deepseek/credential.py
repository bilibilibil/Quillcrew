"""Quillcrew's optional macOS generic password. Never expose the value to the UI."""
import ctypes as c
from contextlib import contextmanager
import sys

SERVICE = b"Quillcrew.DeepSeekHarness"
ACCOUNT = b"headless"
MISSING = -25300


def check(status):
    if status:
        raise ValueError(f"macOS 钥匙串操作失败（{status}），请检查登录钥匙串是否已解锁")


@contextmanager
def item(*, read=False):
    service, account = SERVICE, ACCOUNT
    if sys.platform != "darwin":
        raise ValueError("保存本机凭据需要 macOS 钥匙串；也可在 Harness 中配置连接")
    sec = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ref, contents, length = c.c_void_p(), c.c_void_p(), c.c_uint32()
    status = sec.SecKeychainFindGenericPassword(
        None, len(service), service, len(account), account, c.byref(length) if read else None,
        c.byref(contents) if read else None, c.byref(ref))
    try:
        if status != MISSING:
            check(status)
        yield sec, ref, c.string_at(contents, length.value).decode() if contents else None
    finally:
        if contents:
            sec.SecKeychainItemFreeContent(None, contents)
        if ref:
            core.CFRelease(ref)


def exists():
    if sys.platform != "darwin":
        return False
    with item() as (_, ref, _value):
        return bool(ref)


def load():
    if sys.platform == "darwin":
        with item(read=True) as (_, _ref, value):
            return value
    return None


def save(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 4096 or not all(33 <= ord(x) <= 126 for x in value):
        raise ValueError("请输入有效的 API Key")
    key = value.encode()
    with item() as (sec, ref, _value):
        if ref:
            check(sec.SecKeychainItemModifyAttributesAndData(ref, None, len(key), key))
        else:
            check(sec.SecKeychainAddGenericPassword(
                None, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT, len(key), key, None))


def clear():
    with item() as (sec, ref, _value):
        if ref:
            check(sec.SecKeychainItemDelete(ref))
