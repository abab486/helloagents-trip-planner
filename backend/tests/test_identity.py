"""匿名身份的签名与验签。

这层是「别人的行程不能被读到」的唯一保证：
cookie 里只有 uid，签名防止客户端把 uid 改成别人的。
"""

from __future__ import annotations

from app.infra.identity import is_valid_uid, new_uid, sign, verify


def test_new_uid_is_32_hex():
    uid = new_uid()
    assert is_valid_uid(uid)
    assert uid != new_uid()


def test_sign_and_verify_roundtrip():
    uid = new_uid()
    assert verify(sign(uid)) == uid


def test_tampered_uid_is_rejected():
    token = sign(new_uid())
    forged = "b" * 32 + "." + token.split(".", 1)[1]
    assert verify(forged) is None


def test_tampered_signature_is_rejected():
    token = sign(new_uid())
    uid, _, signature = token.rpartition(".")
    flipped = ("0" if signature[0] != "0" else "1") + signature[1:]
    assert verify(f"{uid}.{flipped}") is None


def test_garbage_is_rejected():
    for value in ("", "abc", "abc.def", "a" * 32, "." + "c" * 32, "None.None"):
        assert verify(value) is None


def test_is_valid_uid_rejects_non_hex():
    assert not is_valid_uid("z" * 32)
    assert not is_valid_uid("A" * 32)  # 大写不接受，避免大小写两套 ID
    assert not is_valid_uid("a" * 31)
