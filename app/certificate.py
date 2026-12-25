"""The certificate that every version of the Mac app is signed with.

macOS ties an app's permissions to its signature. Signed without a certificate, each version is another app to it, and people have to
allow the microphone, the screen and the rest again. With the same certificate, all versions are the same app.

    python3 app/certificate.py          is its key on this Mac?
    python3 app/certificate.py make     makes a new one, for a fork. Whoever has the app then has to allow everything once more

The certificate itself is public (certificate.pem). Its key is in a keychain of its own (KEYCHAIN), and that keychain's password is in
the login keychain, as SERVICE: a backup needs both. Whoever has the key can make apps that macOS takes for this one.
"""
import base64
import contextlib
import datetime
import hashlib
import re
import secrets
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
PUBLIC = HERE / "certificate.pem"
KEYCHAIN = Path.home() / "Library/Keychains/open-skydive-signing.keychain-db"
SERVICE = "open-skydive-signing"
NAME = "Open Skydive"  # everybody who has the app can read it
UNTIL = datetime.date(2049, 12, 31)
CONFIG = f"""[req]
distinguished_name = name
x509_extensions = what_for
prompt = no
[name]
CN = {NAME}
[what_for]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
subjectKeyIdentifier = hash
"""


def security(*commands: str) -> str:
    """Goes in through the tool's input: as arguments, every program on this Mac could read the passwords."""
    p = subprocess.run(["/usr/bin/security", "-i"], input="\n".join(commands) + "\n", capture_output=True, text=True)
    return p.stdout + p.stderr


def openssl(*args, **k) -> bytes:
    p = subprocess.run(["/usr/bin/openssl", *map(str, args)], capture_output=True, **k)
    if p.returncode:
        raise SystemExit("openssl: " + p.stderr.decode(errors="replace")[-500:])
    return p.stdout


def fingerprint() -> str:
    """How codesign and macOS name the certificate."""
    text = PUBLIC.read_text()
    der = base64.b64decode(re.search(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", text, re.S)[1])
    return hashlib.sha1(der).hexdigest()


def rule(app_id: str) -> str:
    """What macOS keeps with a permission: only an app that fulfils it has that permission."""
    return f'identifier "{app_id}" and certificate leaf = H"{fingerprint()}"' if PUBLIC.exists() else "no certificate"


def password() -> str:
    p = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-w"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else ""


def listed() -> list[str]:
    """The keychains that this person's programs look into, without ours."""
    out = subprocess.run(["/usr/bin/security", "list-keychains", "-d", "user"], capture_output=True, text=True).stdout
    return [k for line in out.splitlines() if (k := line.strip().strip('"')) and k != str(KEYCHAIN)]


@contextlib.contextmanager
def signing() -> Iterator[list[str]]:
    """What codesign needs to sign with it; nothing if its key isn't on this Mac. codesign finds a key only in the keychains on the
    person's list. Ours is on it only as long as this lasts: if it stayed there, other programs would ask for its password."""
    word, was = password() if PUBLIC.exists() and KEYCHAIN.exists() else "", listed()
    if not re.fullmatch(r"[0-9a-f]+", word):
        yield []
        return
    try:
        security(f'unlock-keychain -p "{word}" "{KEYCHAIN}"')
        subprocess.run(["/usr/bin/security", "list-keychains", "-d", "user", "-s", *was, str(KEYCHAIN)], check=True)
        found = subprocess.run(["/usr/bin/security", "find-identity", "-p", "codesigning", str(KEYCHAIN)], capture_output=True, text=True).stdout
        yield ["--sign", fingerprint(), "--timestamp=none"] if fingerprint().upper() in found else []
    finally:
        subprocess.run(["/usr/bin/security", "list-keychains", "-d", "user", "-s", *was], check=True)
        security(f'lock-keychain "{KEYCHAIN}"')


def here() -> bool:
    with signing() as key:
        return bool(key)


def make() -> None:
    if KEYCHAIN.exists() or PUBLIC.exists():
        raise SystemExit(f"There is one already ({KEYCHAIN if KEYCHAIN.exists() else PUBLIC}). Move it away first if you mean it: "
                         "everybody would have to allow everything again.")
    if password():
        raise SystemExit(f"The login keychain still has the password of an earlier key, as {SERVICE}. Rename that item first: a new password "
                         "would replace it, and the earlier key could never be used again.")
    was = listed()
    word, once = secrets.token_hex(24), secrets.token_hex(24)
    with tempfile.TemporaryDirectory() as d:  # (only this user can look into it; the bare key never gets there)
        config, both = Path(d, "config"), Path(d, "both.p12")
        config.write_text(CONFIG)
        made = openssl("req", "-x509", "-newkey", "rsa:3072", "-sha256", "-nodes", "-days", (UNTIL - datetime.date.today()).days, "-config", config,
                       "-keyout", "/dev/stdout", "-out", "/dev/stdout")
        both.write_bytes(openssl("pkcs12", "-export", "-name", NAME, "-passout", "env:ONCE", input=made, env={"ONCE": once, "PATH": "/usr/bin:/bin"}))
        said = security(f'create-keychain -p "{word}" "{KEYCHAIN}"', f'unlock-keychain -p "{word}" "{KEYCHAIN}"',
                        f'import "{both}" -k "{KEYCHAIN}" -f pkcs12 -P "{once}" -T /usr/bin/codesign',
                        f'set-key-partition-list -S apple-tool:,apple: -s -k "{word}" "{KEYCHAIN}"',
                        f'add-generic-password -U -a "{NAME}" -s "{SERVICE}" -l "{NAME}: password of the signing keychain" -w "{word}"')
    PUBLIC.write_text(re.search(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----\n", made, re.S)[0].decode())
    subprocess.run(["/usr/bin/security", "list-keychains", "-d", "user", "-s", *was], check=True)  # (a new one may be on it already)
    if not here():
        PUBLIC.unlink()
        raise SystemExit("It didn't work: " + re.sub(r"[0-9a-f]{48}", "…", said)[-600:])


if __name__ == "__main__":
    if sys.argv[1:] == ["make"]:
        make()
    if not PUBLIC.exists():
        print("There is no certificate yet.")
    else:
        print(openssl("x509", "-in", PUBLIC, "-noout", "-subject", "-enddate").decode().strip())
        print("its key is on this Mac" if here() else "its key isn't on this Mac: builds are signed without it, for trying out only")
