import tempfile, unittest
from pathlib import Path
from why_log.mask import env_values, mask

# fake values, assembled at run time so no scanner mistakes them for real ones
def fakes():
    pw = "pw0rd" + "pw0rd"
    return {
        "aws": ("AKIA" + "A1B2C3D4E5F6G7H8", None), "github": ("ghp_" + "a1B2" * 9, None),
        "anthropic": ("sk-ant-" + "x9Yz" * 10, None), "jwt": ("eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20, None),
        "pem": ("-----BEGIN " + "PRIVATE KEY-----\nMIIsecretbody\n-----END PRIVATE KEY-----", "MIIsecretbody"),
        "pem_unterminated": ("-----BEGIN " + "RSA PRIVATE KEY-----\nMIIsecretbody", "MIIsecretbody"),
        "bearer": ("Bearer " + "q1w2e3r4" * 4, "q1w2e3r4q1w2"), "url": ("postgres://u:" + pw + "@db/x", pw),
        "rrn": ("010101-" + "3123456", None), "phone": ("010-" + "1234-5678", None),
        "email": ("someone" + "@example.com", None), "assign": ("password = " + pw, pw),
        "entropy": ("Zx8Qm2Vn7Lp4Rt9Ks3Wd" + "6Yb1Hc5Jf0Gu", None),
    }

class MaskTest(unittest.TestCase):
    def test_every_fake_is_removed(self):
        for kind, (text, part) in fakes().items():
            out, counts = mask(f"값은 {text} 입니다")
            self.assertNotIn(part or text, out, kind)
            self.assertTrue(counts, kind)

    def test_env_value_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text('export DB_PW="hunter2hunter2"\nDEBUG=true\n')
            out, _ = mask("비번 hunter2hunter2 true", env_values(tmp))
            self.assertNotIn("hunter2hunter2", out)
            self.assertIn("true", out)

    def test_plain_prose_untouched(self):
        s = "PostgreSQL 대신 SQLite를 쓰기로 했다. 커밋 3f2a9c1 참고"
        self.assertEqual(mask(s), (s, {}))
