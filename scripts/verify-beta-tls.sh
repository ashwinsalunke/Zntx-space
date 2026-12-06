#!/usr/bin/env bash
# Exercise issuance and automatic renewal with a private ACME fixture.
set -euo pipefail
umask 077
edge_image=${1:?Pass the built private beta edge image}
pebble_image=${2:?Pass the local Pebble fixture image}
tools_image=${3:?Pass a local Linux image with curl and openssl}
if ! docker run --rm --network none "$tools_image" sh -ec 'command -v curl >/dev/null; command -v openssl >/dev/null'; then
  echo "The fixture tools image must provide curl and openssl, and Docker must be available." >&2
  exit 1
fi

mkdir -p .tools
fixture=$(mktemp -d "$PWD/.tools/beta-acme.XXXXXXXX")
network="scrapetx-acme-${fixture##*.}"
pebble="${network}-ca"
edge="${network}-edge"
certs="${network}-certs"
cleanup() {
  docker rm -f "$edge" "$pebble" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  docker volume rm "$certs" >/dev/null 2>&1 || true
  rm -f "$fixture"/{pebble-cert.pem,pebble-key.pem,issue-ca.pem,config.json,Caddyfile}
  rmdir "$fixture"
}
trap cleanup EXIT

docker network create --internal "$network" >/dev/null
docker volume create "$certs" >/dev/null
docker run --rm --network none -v "$fixture:/fixture" --entrypoint openssl "$tools_image" req \
  -x509 -newkey rsa:2048 -noenc -days 1 -subj "/CN=pebble" -addext "subjectAltName=DNS:pebble" \
  -keyout /fixture/pebble-key.pem -out /fixture/pebble-cert.pem >/dev/null 2>&1
chmod 644 "$fixture/pebble-cert.pem"

cat > "$fixture/config.json" <<'JSON'
{
  "pebble": {
    "listenAddress": "0.0.0.0:14000",
    "managementListenAddress": "0.0.0.0:15000",
    "certificate": "/fixture/pebble-cert.pem",
    "privateKey": "/fixture/pebble-key.pem",
    "httpPort": 8080,
    "tlsPort": 8443,
    "profiles": { "default": { "description": "Short-lived rehearsal", "validityPeriod": 50 } }
  }
}
JSON
cat > "$fixture/Caddyfile" <<'CADDY'
{
	admin off
	http_port 8080
	https_port 8443
	auto_https disable_redirects
	acme_ca https://pebble:14000/dir
	acme_ca_root /fixture/pebble-cert.pem
	cert_lifetime 50s
	renew_interval 1s
	renewal_window_ratio 0.5
	import /etc/scrapetx/server-options.caddy
}
http://beta.example.test {
	redir https://beta.example.test{uri} 308
}
beta.example.test {
	respond "ACME rehearsal"
}
CADDY
chmod 644 "$fixture/Caddyfile"

docker run -d --name "$pebble" --network "$network" --network-alias pebble --cap-drop ALL \
  -e PEBBLE_VA_NOSLEEP=1 -e PEBBLE_AUTHZREUSE=0 \
  -v "$fixture:/fixture:ro" "$pebble_image" -config /fixture/config.json >/dev/null
docker run -d --name "$edge" --network "$network" --network-alias beta.example.test --cap-drop ALL \
  -v "$fixture/Caddyfile:/fixture/Caddyfile:ro" -v "$fixture/pebble-cert.pem:/fixture/pebble-cert.pem:ro" \
  -v "$certs:/data" "$edge_image" run --config /fixture/Caddyfile --adapter caddyfile >/dev/null

if ! docker run --rm --network "$network" -v "$fixture:/fixture" "$tools_image" sh -euc '
  for index in $(seq 1 20); do
    if curl --fail --silent --max-time 2 --cacert /fixture/pebble-cert.pem https://pebble:15000/roots/0 > /fixture/issue-ca.pem; then break; fi
    sleep 1
  done
  test -s /fixture/issue-ca.pem
  serial() {
    timeout 5 openssl s_client -connect beta.example.test:8443 -servername beta.example.test \
      -verify_hostname beta.example.test -verify_return_error -CAfile /fixture/issue-ca.pem \
      -showcerts </dev/null 2>/dev/null | openssl x509 -noout -serial 2>/dev/null
  }
  for index in $(seq 1 90); do
    issued=$(serial) || issued=
    if test -n "$issued"; then break; fi
    sleep 1
  done
  if test -z "$issued"; then
    echo "Could not verify the issued certificate." >&2
    curl --fail --show-error --silent --max-time 3 --cacert /fixture/issue-ca.pem https://beta.example.test:8443/ >&2
    exit 1
  fi
  echo "Observed the first trusted certificate serial."
  curl --fail --show-error --silent --max-time 3 --cacert /fixture/issue-ca.pem https://beta.example.test:8443/ | grep -q "ACME rehearsal"
  test "$(curl --silent --max-time 3 --output /dev/null --write-out "%{http_code}" http://beta.example.test:8080/)" = 308
  for index in $(seq 1 75); do
    renewed=$(serial) || renewed=
    if test -n "$renewed" && test "$renewed" != "$issued"; then
      curl --fail --show-error --silent --max-time 3 --cacert /fixture/issue-ca.pem https://beta.example.test:8443/ | grep -q "ACME rehearsal"
      echo "PASS: Caddy issued a trusted certificate and automatically renewed to a different serial."
      exit 0
    fi
    sleep 1
  done
  echo "Did not observe a new trusted certificate serial." >&2
  exit 1
'; then
  docker logs "$pebble" 2>&1 | tail -n 15
  docker logs "$edge" 2>&1 | tail -n 20
  exit 1
fi
