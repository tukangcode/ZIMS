"""
tls_cert.py — 2-tier Local PKI for Terra HTTPS Server (v3, NameConstrained):
  1. Local Root CA (terra_ca.pem / terra_ca_key.pem) with KeyCertSign and
     X.509 NameConstraints restricting trust strictly to localhost, .local,
     loopback, RFC 1918 private LAN subnets, and Tailscale CGNAT (100.64.0.0/10).
  2. Leaf Server Certificate (terra_cert.pem / terra_key.pem) signed by Local Root CA
     with BasicConstraints(ca=False), ExtendedKeyUsage(SERVER_AUTH), and SANs
     for localhost, 127.0.0.1, and all active local LAN IPv4 addresses.
"""
import datetime
import ipaddress
import json
import os
import subprocess

PKI_VERSION = 3


def _chmod_private(path):
    if os.name != 'nt':
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _load_meta(meta_path):
    if not os.path.isfile(meta_path):
        return None
    try:
        with open(meta_path, 'r', encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return None


def _is_cert_valid(ca_path, ca_key_path, cert_path, key_path, meta):
    if not (os.path.isfile(ca_path) and os.path.isfile(ca_key_path)
            and os.path.isfile(cert_path) and os.path.isfile(key_path) and meta):
        return False
    if int(meta.get('pki_version') or 1) < PKI_VERSION:
        return False
    exp_s = meta.get('expires_at')
    if not exp_s:
        return False
    try:
        exp = datetime.datetime.fromisoformat(exp_s)
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=datetime.timezone.utc)
        now = datetime.datetime.now(datetime.timezone.utc)
        return exp > (now + datetime.timedelta(days=7))
    except Exception:
        return False


def _normalize_ip_list(lan_ip=None, lan_ips=None):
    ips = ['127.0.0.1']
    raw = []
    if lan_ip:
        raw.append(lan_ip)
    if lan_ips:
        raw.extend(lan_ips)
    for item in raw:
        s = str(item or '').strip()
        if not s or s in ips:
            continue
        try:
            obj = ipaddress.ip_address(s)
            if obj.version == 4:
                ips.append(str(obj))
        except ValueError:
            continue
    return ips


def _ca_has_name_constraints(ca_cert):
    from cryptography import x509
    try:
        ca_cert.extensions.get_extension_for_class(x509.NameConstraints)
        return True
    except x509.ExtensionNotFound:
        return False


def ensure_cert(certs_dir, lan_ip='127.0.0.1', lan_ips=None, force=False):
    os.makedirs(certs_dir, exist_ok=True)
    ca_path = os.path.join(certs_dir, 'terra_ca.pem')
    ca_key_path = os.path.join(certs_dir, 'terra_ca_key.pem')
    cert_path = os.path.join(certs_dir, 'terra_cert.pem')
    key_path = os.path.join(certs_dir, 'terra_key.pem')
    meta_path = os.path.join(certs_dir, 'cert_meta.json')

    want_ips = _normalize_ip_list(lan_ip=lan_ip, lan_ips=lan_ips)
    meta = _load_meta(meta_path)
    if not force and _is_cert_valid(ca_path, ca_key_path, cert_path, key_path, meta):
        existing_sans = set(meta.get('san_ips') or [])
        if all(ip in existing_sans for ip in want_ips):
            return cert_path, key_path, meta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.datetime.now(datetime.timezone.utc)

    # 1. Reuse existing NameConstrained Local Root CA unless missing/forced/expired/legacy
    ca_cert = None
    ca_key = None
    if not force and os.path.isfile(ca_path) and os.path.isfile(ca_key_path):
        try:
            ca_key = serialization.load_pem_private_key(open(ca_key_path, 'rb').read(), password=None)
            ca_cert = x509.load_pem_x509_certificate(open(ca_path, 'rb').read())
            if (ca_cert.not_valid_after_utc <= (now + datetime.timedelta(days=30))
                    or not _ca_has_name_constraints(ca_cert)):
                ca_cert = None
                ca_key = None
        except Exception:
            ca_cert = None
            ca_key = None

    if ca_cert is None or ca_key is None:
        ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        ca_name = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, 'Terra Local Root CA'),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'ZIM Maker Kit Local'),
        ])
        ca_expires = now + datetime.timedelta(days=3650)
        name_constraints = x509.NameConstraints(
            permitted_subtrees=[
                x509.DNSName('localhost'),
                x509.DNSName('.local'),
                x509.IPAddress(ipaddress.ip_network('127.0.0.0/8')),
                x509.IPAddress(ipaddress.ip_network('10.0.0.0/8')),
                x509.IPAddress(ipaddress.ip_network('172.16.0.0/12')),
                x509.IPAddress(ipaddress.ip_network('192.168.0.0/16')),
                x509.IPAddress(ipaddress.ip_network('100.64.0.0/10')),
            ],
            excluded_subtrees=None,
        )
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(ca_name)
            .issuer_name(ca_name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(ca_expires)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(name_constraints, critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True, content_commitment=False, key_encipherment=False,
                    data_encipherment=False, key_agreement=False, key_cert_sign=True,
                    crl_sign=True, encipher_only=False, decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        with open(ca_key_path, 'wb') as fh:
            fh.write(ca_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            ))
        _chmod_private(ca_key_path)
        with open(ca_path, 'wb') as fh:
            fh.write(ca_cert.public_bytes(serialization.Encoding.PEM))

    # 2. Generate Leaf Server Certificate signed by Local Root CA
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, 'Terra Offline ZIM Server'),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'ZIM Maker Kit Local'),
    ])
    expires = now + datetime.timedelta(days=825)

    san_entries = [x509.DNSName('localhost')]
    san_ips = []
    # Only include private/loopback/CGNAT IPs allowed by NameConstraints
    allowed_nets = (
        ipaddress.ip_network('127.0.0.0/8'),
        ipaddress.ip_network('10.0.0.0/8'),
        ipaddress.ip_network('172.16.0.0/12'),
        ipaddress.ip_network('192.168.0.0/16'),
        ipaddress.ip_network('100.64.0.0/10'),
    )
    for ip_s in want_ips:
        try:
            ip_obj = ipaddress.ip_address(ip_s)
            if any(ip_obj in net for net in allowed_nets):
                san_entries.append(x509.IPAddress(ip_obj))
                san_ips.append(str(ip_obj))
        except ValueError:
            pass

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(expires)
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=True,
                data_encipherment=False, key_agreement=False, key_cert_sign=False,
                crl_sign=False, encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    with open(key_path, 'wb') as fh:
        fh.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
    _chmod_private(key_path)
    with open(cert_path, 'wb') as fh:
        fh.write(cert.public_bytes(serialization.Encoding.PEM))
        fh.write(ca_cert.public_bytes(serialization.Encoding.PEM))

    meta = {
        'pki_version': PKI_VERSION,
        'cn': 'Terra Offline ZIM Server',
        'ca_cn': 'Terra Local Root CA',
        'ca_file': 'terra_ca.pem',
        'name_constrained': True,
        'san_dns': ['localhost'],
        'san_ips': san_ips,
        'created_at': now.isoformat(),
        'expires_at': expires.isoformat(),
    }
    with open(meta_path, 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, indent=2)

    return cert_path, key_path, meta


def trust_ca_on_system(ca_path):
    if not os.path.isfile(ca_path):
        return {'ok': False, 'error': 'Local Root CA file not found'}
    if os.name == 'nt':
        try:
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            res = subprocess.run(
                ['certutil', '-user', '-addstore', 'Root', ca_path],
                capture_output=True, text=True, timeout=15, creationflags=flags,
            )
            if res.returncode == 0:
                return {
                    'ok': True,
                    'message': 'Terra Local Root CA (Name-Constrained to private LAN/localhost) installed into Windows Trusted Root store. Restart browser to clear warnings.',
                }
            return {'ok': False, 'error': (res.stderr or res.stdout or 'certutil failed').strip()}
        except Exception as e:
            return {'ok': False, 'error': str(e)}
    return {
        'ok': False,
        'manual': True,
        'command': f'sudo cp "{ca_path}" /usr/local/share/ca-certificates/terra-local.crt && sudo update-ca-certificates',
        'message': 'Run the command above (or import terra_ca.pem in Firefox Settings -> Certificates -> Authorities).',
    }
