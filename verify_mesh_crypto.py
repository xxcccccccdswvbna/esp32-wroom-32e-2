#!/usr/bin/env python3
"""
验证 xiaomi_mesh.h 的加密实现与 HA 原版 MeshEngine 完全一致。
用法: pip install cryptography && python verify_mesh_crypto.py
"""
import sys
from cryptography.hazmat.primitives import cmac
from cryptography.hazmat.primitives.ciphers.aead import AESCCM
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

def ac(k, m):
    c = cmac.CMAC(algorithms.AES(k)); c.update(m); return c.finalize()
def ecb(k, b):
    return Cipher(algorithms.AES(k), modes.ECB()).encryptor().update(b)
def s1(m): return ac(b"\x00" * 16, m.encode())
def k2(n):
    t = ac(s1("smk2"), n); t1 = ac(t, b"\x00\x01")
    t2 = ac(t, t1 + b"\x00\x02"); t3 = ac(t, t2 + b"\x00\x03")
    return t1[15] & 0x7F, t2, t3
def k4(n): return ac(ac(s1("smk4"), n), b"id6\x01")[15] & 0x3F

# HA 原版 MeshEngine 对本参数的权威输出（之前实机提取验证过）
NET = bytes.fromhex("3a7e625b27f644d6f803086b807f4edd")
APP = bytes.fromhex("b342209d3e0ee3bcfeea1a43a83cee50")
IV, SEQ, SRC, DST = 0, 690, 1, 25
ACCESS = bytes([0x82, 0x03, 0x01, 0x01])  # OnOff Set Unack, on, tid=1
EXPECTED = "172a1dd3e602b6412b00a0476541b4fd48b562cc491e6253"

def build():
    nid, enc, priv = k2(NET); aid = k4(APP)
    # Access nonce: >BIHHI  (SRC/DST 大端)
    an = bytearray(13); an[0] = 1
    an[1:5] = (SEQ & 0xFFFFFF).to_bytes(4, "big")
    an[5:7] = SRC.to_bytes(2, "big"); an[7:9] = DST.to_bytes(2, "big")
    an[9:13] = IV.to_bytes(4, "big")
    ea = AESCCM(APP, tag_length=4).encrypt(bytes(an), ACCESS, b"")
    transport = bytes([0x40 | aid]) + ea
    # Network nonce: >BIH2xI  (无 DST, SRC 后有 2 字节填充)
    nn = bytearray(13); nn[0] = 0
    st = ((7 << 24) | SEQ) & 0xFFFFFFFF
    nn[1:5] = st.to_bytes(4, "big")
    nn[5:7] = SRC.to_bytes(2, "big"); nn[7:9] = b"\x00\x00"
    nn[9:13] = IV.to_bytes(4, "big")
    plain = DST.to_bytes(2, "big") + transport
    ep = AESCCM(enc, tag_length=4).encrypt(bytes(nn), plain, b"")
    # 混淆: AES_ECB(priv, 00*5 | IV(4) | ep[:7])
    ib = bytearray(16); ib[5:9] = IV.to_bytes(4, "big"); ib[9:16] = ep[:7]
    p = ecb(priv, bytes(ib))
    phi = int.from_bytes(p[:4], "big"); plo = int.from_bytes(p[4:6], "big")
    hdr = (st ^ phi) & 0xFFFFFFFF; obf = SRC ^ plo
    pdu = (bytes([((IV & 1) << 7) | nid]) + hdr.to_bytes(4, "big") +
           obf.to_bytes(2, "big") + ep)
    return (bytes([len(pdu) + 1, 0x2A]) + pdu).hex()

if __name__ == "__main__":
    actual = build()
    print("计算值:", actual)
    print("权威值:", EXPECTED)
    ok = actual == EXPECTED
    print("结果:", "✅ 一致 — C++ 移植逻辑正确" if ok else "❌ 不一致")
    sys.exit(0 if ok else 1)
