#!/bin/bash
# Akamai Cloud Pulse -> Datadog (unofficial)
#
# Linode StackScript: creates a small Linode that runs the Datadog Agent with the
# Akamai Cloud Pulse check, so Cloud Pulse metrics show up in Datadog after you
# enter your keys. Tested on Ubuntu 24.04 LTS. A Nanode (1 GB) is enough.
#
# Source: https://github.com/ymori-aka/datadog-akamai-cloud-pulse
#
# <UDF name="LINODE_TOKEN_PASSWORD" label="Akamai Cloud personal access token (read-only: Monitor, plus each service you collect)" />
# <UDF name="DD_API_KEY_PASSWORD" label="Datadog API key" />
# <UDF name="DD_SITE" label="Datadog site" oneof="datadoghq.com,us3.datadoghq.com,us5.datadoghq.com,datadoghq.eu,ap1.datadoghq.com,ap2.datadoghq.com,ddog-gov.com" default="datadoghq.com" />
# <UDF name="CLOUD_PULSE_SERVICES" label="Cloud Pulse services to collect" manyof="dbaas,nodebalancer,objectstorage,lke,logs,linode,blockstorage" default="dbaas,nodebalancer,objectstorage,lke,logs,linode,blockstorage" />
# <UDF name="DD_APP_KEY_PASSWORD" label="Datadog application key (optional: creates the dashboard and monitors, not stored)" default="" />
# <UDF name="DD_EXTRA_TAGS" label="Extra tags for every metric, comma separated (optional)" example="env:prod,team:sre" default="" />
# <UDF name="CHECK_VERSION" label="Integration version" default="0.3.0" />

set -euo pipefail
# No `set -x`: it would write the keys to the log.

readonly REPO="ymori-aka/datadog-akamai-cloud-pulse"
readonly CONTAINER="datadog-agent-cloud-pulse"
readonly ETC_DIR="/etc/akamai-cloud-pulse"
readonly ALL_SERVICES="dbaas,nodebalancer,objectstorage,lke,logs,linode,blockstorage"
readonly DD_SITES="datadoghq.com,us3.datadoghq.com,us5.datadoghq.com,datadoghq.eu,ap1.datadoghq.com,ap2.datadoghq.com,ddog-gov.com"

log() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
fail() {
    log "ERROR: $*"
    exit 1
}

# Returns 0 when every comma-separated item of $1 is listed in $2.
all_in() {
    local item
    local IFS=','
    for item in $1; do
        [[ ",$2," == *",$item,"* ]] || return 1
    done
}

validate_inputs() {
    [[ -n "${LINODE_TOKEN_PASSWORD:-}" ]] || fail "The Akamai Cloud personal access token is empty"
    [[ -n "${DD_API_KEY_PASSWORD:-}" ]] || fail "The Datadog API key is empty"
    [[ ",$DD_SITES," == *",${DD_SITE:-},"* ]] || fail "Unknown Datadog site: ${DD_SITE:-}"
    [[ -n "${CLOUD_PULSE_SERVICES:-}" ]] || fail "Select at least one Cloud Pulse service"
    all_in "$CLOUD_PULSE_SERVICES" "$ALL_SERVICES" || fail "Unsupported Cloud Pulse service in: $CLOUD_PULSE_SERVICES"
    [[ "${CHECK_VERSION:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "The integration version must look like 1.2.3"
    # Tags end up in YAML and in the Agent environment; keep them to Datadog's tag characters.
    [[ "${DD_EXTRA_TAGS:-}" =~ ^[A-Za-z0-9_:./,-]*$ ]] || fail "Tags may only contain letters, digits and _:./-"
}

# Writes an HTTP header file readable by root only, so keys never appear on a command line.
write_header() {
    local file="$1" header="$2"
    (umask 077 && printf '%s\n' "$header" >"$file")
}

check_credentials() {
    local headers="$ETC_DIR/.headers" status
    write_header "$headers" "DD-API-KEY: $DD_API_KEY_PASSWORD"
    status=$(curl -sS -o /dev/null -w '%{http_code}' -H "@$headers" "https://api.$DD_SITE/api/v1/validate") || status="000"
    [[ "$status" == "200" ]] || fail "The Datadog API key was not accepted by $DD_SITE (HTTP $status). Check the key and the site."

    write_header "$headers" "Authorization: Bearer $LINODE_TOKEN_PASSWORD"
    status=$(curl -sS -o /dev/null -w '%{http_code}' -H "@$headers" "https://api.linode.com/v4/monitor/services") || status="000"
    rm -f "$headers"
    [[ "$status" == "200" ]] || fail "The Akamai Cloud token was not accepted (HTTP $status). It needs the Monitor read-only scope."
    log "Datadog API key and Akamai Cloud token accepted"
}

# Prints the check configuration. The token is not in it: the Agent reads it from a file.
render_check_config() {
    local service tag
    printf 'init_config:\n\ninstances:\n'
    printf '  - personal_access_token: ENC[file@/run/secrets/linode_pat]\n'
    printf '    min_collection_interval: 60\n'
    printf '    empty_default_hostname: true\n'
    if [[ -n "${DD_EXTRA_TAGS:-}" ]]; then
        printf '    tags:\n'
        local IFS=','
        for tag in $DD_EXTRA_TAGS; do
            [[ -n "$tag" ]] && printf '      - "%s"\n' "$tag"
        done
    fi
    printf '    services:\n'
    local IFS=','
    for service in $CLOUD_PULSE_SERVICES; do
        printf '      - service_type: %s\n' "$service"
    done
}

# Prints the Agent environment. Only the Cloud Pulse check and host metrics run.
render_agent_env() {
    local hostname="$1"
    printf 'DD_API_KEY=%s\n' "$DD_API_KEY_PASSWORD"
    printf 'DD_SITE=%s\n' "$DD_SITE"
    printf 'DD_HOSTNAME=%s\n' "$hostname"
    printf 'DD_TAGS=%s\n' "${DD_EXTRA_TAGS//,/ }"
    printf 'DD_SECRET_BACKEND_COMMAND=/readsecret_multiple_providers.sh\n'
    printf 'DD_LOGS_ENABLED=false\n'
    printf 'DD_APM_ENABLED=false\n'
    printf 'DD_PROCESS_AGENT_ENABLED=false\n'
    printf 'DD_PROCESS_CONFIG_PROCESS_COLLECTION_ENABLED=false\n'
    printf 'DD_ENABLE_METADATA_COLLECTION=true\n'
}

write_config() {
    local hostname="$1"
    install -d -m 0700 "$ETC_DIR" "$ETC_DIR/secrets"
    install -d -m 0755 "$ETC_DIR/conf.d/akamai_cloud_pulse.d"
    (umask 077 && printf '%s' "$LINODE_TOKEN_PASSWORD" >"$ETC_DIR/secrets/linode_pat")
    render_check_config >"$ETC_DIR/conf.d/akamai_cloud_pulse.d/conf.yaml"
    (umask 077 && render_agent_env "$hostname" >"$ETC_DIR/agent.env")
}

install_packages() {
    log "Installing Docker, the firewall and automatic security updates"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q
    apt-get install -y -q docker.io ufw unattended-upgrades curl ca-certificates python3
    systemctl enable --now docker
    ufw allow OpenSSH
    ufw --force enable
}

start_agent() {
    local image="ghcr.io/${REPO%%/*}/datadog-agent-akamai-cloud-pulse:$CHECK_VERSION"
    log "Starting $image"
    docker pull -q "$image" || fail "Cannot pull $image. Is version $CHECK_VERSION released?"
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    docker run -d --name "$CONTAINER" --restart unless-stopped \
        --env-file "$ETC_DIR/agent.env" \
        -v "$ETC_DIR/conf.d/akamai_cloud_pulse.d:/conf.d/akamai_cloud_pulse.d:ro" \
        -v "$ETC_DIR/secrets/linode_pat:/run/secrets/linode_pat:ro" \
        -v /proc/:/host/proc/:ro \
        -v /sys/fs/cgroup/:/host/sys/fs/cgroup:ro \
        "$image" >/dev/null
}

# Waits for the first run of the check and prints its status section.
report_check_status() {
    local status
    for _ in $(seq 1 30); do
        status=$(docker exec "$CONTAINER" agent status 2>/dev/null | sed -n '/^    akamai_cloud_pulse (/,/^$/p') || true
        if [[ "$status" == *"Total Runs: "[1-9]* ]]; then
            log "Akamai Cloud Pulse check status:"
            printf '%s\n' "$status"
            return 0
        fi
        sleep 10
    done
    log "The check has not run yet. Look at: docker exec $CONTAINER agent status"
}

# Creates the dashboard and monitors with the application key, skipping ones that exist.
# The key is passed through the environment of this one process and never written to disk.
install_assets() {
    log "Creating the dashboard and monitors"
    DD_API_KEY="$DD_API_KEY_PASSWORD" DD_APP_KEY="$DD_APP_KEY_PASSWORD" DD_SITE="$DD_SITE" \
        ASSETS_REF="v$CHECK_VERSION" ASSETS_REPO="$REPO" python3 - <<'PY' || log "WARNING: could not create the dashboard and monitors"
import json, os, sys, urllib.parse, urllib.request

site, ref, repo = os.environ['DD_SITE'], os.environ['ASSETS_REF'], os.environ['ASSETS_REPO']
headers = {
    'DD-API-KEY': os.environ['DD_API_KEY'],
    'DD-APPLICATION-KEY': os.environ['DD_APP_KEY'],
    'Content-Type': 'application/json',
}


def call(method, path, body=None):
    req = urllib.request.Request(
        f'https://api.{site}{path}', method=method, headers=headers,
        data=None if body is None else json.dumps(body).encode(),
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch(path):
    url = f'https://raw.githubusercontent.com/{repo}/{ref}/akamai_cloud_pulse/assets/{path}'
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.load(resp)


def listing(directory):
    url = f'https://api.github.com/repos/{repo}/contents/akamai_cloud_pulse/assets/{directory}?ref={ref}'
    with urllib.request.urlopen(url, timeout=30) as resp:
        return sorted(item['name'] for item in json.load(resp) if item['name'].endswith('.json'))


try:
    titles = {d.get('title') for d in call('GET', '/api/v1/dashboard').get('dashboards', [])}
    for name in listing('dashboards'):
        dashboard = fetch(f'dashboards/{name}')
        if dashboard['title'] in titles:
            print(f'  exists:  dashboard {dashboard["title"]}')
            continue
        url = call('POST', '/api/v1/dashboard', dashboard).get('url', '')
        print(f'  created: dashboard {dashboard["title"]} https://app.{site}{url}')

    fields = ('name', 'type', 'query', 'message', 'tags', 'options', 'priority')
    for name in listing('monitors'):
        definition = fetch(f'monitors/{name}')['definition']
        monitor = {k: definition[k] for k in fields if definition.get(k) is not None}
        query = urllib.parse.urlencode({'name': monitor['name']})
        if any(m.get('name') == monitor['name'] for m in call('GET', f'/api/v1/monitor?{query}')):
            print(f'  exists:  monitor {monitor["name"]}')
            continue
        call('POST', '/api/v1/monitor', monitor)
        print(f'  created: monitor {monitor["name"]}')
except urllib.error.HTTPError as e:
    sys.exit(f'Datadog or GitHub refused a request: {e.code} {e.reason} ({e.url})')
except (urllib.error.URLError, KeyError, ValueError) as e:
    sys.exit(f'Could not create the dashboard and monitors: {e}')
PY
}

main() {
    exec > >(tee -a /var/log/stackscript.log) 2>&1
    validate_inputs
    install_packages
    install -d -m 0700 "$ETC_DIR"
    check_credentials
    write_config "cloud-pulse-$(head -c 8 /etc/machine-id)"
    start_agent
    if [[ -n "${DD_APP_KEY_PASSWORD:-}" ]]; then
        install_assets
    fi
    report_check_status
    unset LINODE_TOKEN_PASSWORD DD_API_KEY_PASSWORD DD_APP_KEY_PASSWORD
    log "Done. Metrics appear in Datadog as akamai_cloud_pulse.* within a few minutes."
    log "Status: docker exec $CONTAINER agent status | Config: $ETC_DIR"
}

# Run only when executed, so the functions can be sourced for testing.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
