#!/usr/bin/env bash
set -euo pipefail

CONFIG_FILE="${1:-trufflehog-config.yaml}"

cat > "$CONFIG_FILE" <<'EOF'
detectors:

  # Base64 encoded 256-bit keys
  - name: Generic-Base64-256
    keywords: ["="]
    regex:
      secret: '(?:^|[^A-Za-z0-9+/])([A-Za-z0-9+/]{43}=)(?:$|[^A-Za-z0-9+/=])'
    entropy: 3.5

  # Base64 encoded 512-bit keys
  - name: Generic-Base64-512
    keywords: ["=="]
    regex:
      secret: '(?:^|[^A-Za-z0-9+/])([A-Za-z0-9+/]{86}==)(?:$|[^A-Za-z0-9+/=])'
    entropy: 3.5

  # WireGuard private and preshared keys
  - name: WireGuard-Secret
    keywords: [PrivateKey, PresharedKey]
    regex:
      secret: '(?i)(?:PrivateKey|PresharedKey)\s*=\s*([A-Za-z0-9+/]{43}=)'

  # AWS access key identifiers
  - name: AWS-Access-Key
    keywords: [AKIA, ASIA]
    regex:
      secret: '\b((?:AKIA|ASIA)[A-Z0-9]{16})\b'

  # AWS secret access keys
  - name: AWS-Secret-Key
    keywords: [aws_secret_access_key, awsSecretAccessKey]
    regex:
      secret: |-
        (?i)aws[_-]?secret[_-]?access[_-]?key["']?\s*[=:]\s*["']?([A-Za-z0-9/+=]{40})

  # Hardcoded passwords
  - name: Generic-Password
    keywords: [password, passwd, pwd, passphrase]
    regex:
      secret: |-
        (?i)(?:password|passwd|pwd|passphrase)["']?\s*[=:]\s*["']?([^\s"'`,;#${}]{4,128})
    entropy: 1.5

  # Generic API keys
  - name: Generic-API-Key
    keywords: [api_key, apikey, api-key, access_key]
    regex:
      secret: |-
        (?i)(?:api[_-]?key|access[_-]?key)["']?\s*[=:]\s*["']?([A-Za-z0-9_+/=.-]{12,256})
    entropy: 2.5

  # Generic tokens
  - name: Generic-Token
    keywords: [token]
    regex:
      secret: |-
        (?i)(?:access[_-]?token|refresh[_-]?token|auth[_-]?token|bot[_-]?token|token)["']?\s*[=:]\s*["']?([A-Za-z0-9_+/:=.-]{12,512})
    entropy: 2.5

  # JWT signing secrets
  - name: JWT-Secret
    keywords: [jwt]
    regex:
      secret: |-
        (?i)jwt[_-]?(?:secret|key|signing[_-]?key)["']?\s*[=:]\s*["']?([^\s"'`,;#${}]{8,256})
    entropy: 2.0

  # Database credentials
  - name: Database-Password
    keywords: [postgres, mysql, mariadb, redis, mongo, db, database]
    regex:
      secret: |-
        (?i)(?:postgres|postgresql|mysql|mariadb|redis|mongo|mongodb|db|database)[_-]?(?:password|passwd|pwd)["']?\s*[=:]\s*["']?([^\s"'`,;#${}]{4,128})
    entropy: 1.5

  # Database and service connection URIs
  - name: Connection-URI
    keywords: [postgres://, postgresql://, mysql://, mongodb://, mongodb+srv://, redis://, amqp://, ftp://]
    regex:
      secret: |-
        (?i)(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqps?|ftp)://[^:\s/@]*:([^@\s]+)@

  # Symmetric encryption and signing keys
  - name: Encryption-Key
    keywords: [encryption, aes, hmac, signing, cipher]
    regex:
      secret: |-
        (?i)(?:encryption|aes|hmac|signing|cipher)[_-]?(?:key|secret)["']?\s*[=:]\s*["']?([A-Za-z0-9_+/=.-]{16,256})
    entropy: 3.0

  # Hexadecimal 128, 256 and 512-bit keys
  - name: Hexadecimal-Secret
    keywords: [secret, private, key]
    regex:
      secret: |-
        (?i)(?:secret|private[_-]?key|encryption[_-]?key|key)["']?\s*[=:]\s*["']?([a-f0-9]{128}|[a-f0-9]{64}|[a-f0-9]{32})\b
    entropy: 3.0

  # Webhook signing secrets
  - name: Webhook-Secret
    keywords: [webhook]
    regex:
      secret: |-
        (?i)webhook[_-]?(?:secret|token|key)["']?\s*[=:]\s*["']?([A-Za-z0-9_+/=.-]{8,256})
    entropy: 2.0

  # OAuth client secrets
  - name: OAuth-Client-Secret
    keywords: [client_secret, clientSecret, client-secret]
    regex:
      secret: |-
        (?i)client[_-]?secret["']?\s*[=:]\s*["']?([A-Za-z0-9_+/=.-]{8,256})
    entropy: 2.0

  # HTTP Bearer authentication
  - name: Bearer-Token
    keywords: [bearer]
    regex:
      secret: '(?i)\bBearer\s+([A-Za-z0-9_+/=.-]{16,512})'
    entropy: 3.0

  # HTTP Basic authentication
  - name: Basic-Auth
    keywords: ["basic "]
    regex:
      secret: '(?i)\bBasic\s+([A-Za-z0-9+/]{8,256}={0,2})'

  # Ansible credentials
  - name: Ansible-Password
    keywords: [ansible_password, ansible_ssh_pass, ansible_become_pass, vault_password]
    regex:
      secret: |-
        (?i)(?:ansible_password|ansible_ssh_pass|ansible_become_pass(?:word)?|vault_password)["']?\s*[=:]\s*["']?([^\s"'`,;#${}]{4,128})

  # Generic application secrets
  - name: Application-Secret
    keywords: [secret]
    regex:
      secret: |-
        (?i)(?:secret[_-]?key|app[_-]?secret|secret)["']?\s*[=:]\s*["']?([^\s"'`,;#${}]{8,256})
    entropy: 2.5

EOF

echo "TruffleHog custom detector configuration generated: $CONFIG_FILE"
