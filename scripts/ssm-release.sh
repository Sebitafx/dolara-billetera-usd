#!/usr/bin/env bash
# Runner de Actions. El comando remoto tiene tiempo máximo y lock propios.
set -euo pipefail
stage=${1:?scan o deploy}
[[ "$stage" == scan || "$stage" == deploy ]]
[[ "$GITHUB_SHA" =~ ^[a-f0-9]{40}$ && "$RELEASE_PREFIX" =~ ^s3://[a-z0-9.-]+/releases/ci/[0-9]+-[0-9]+$ ]]
[[ "$MANIFEST_SHA" =~ ^[a-f0-9]{64}$ && "$INSTANCE_ID" =~ ^i-[a-f0-9]+$ ]]
args=$(printf ' %q' "$stage" "$RELEASE_PREFIX" "$GITHUB_SHA" "$MANIFEST_SHA")
script=$(cat scripts/remote-release.sh)
params=$(jq -n --arg cmd "bash -s --$args <<'BILLETERA_REMOTE'
$script
BILLETERA_REMOTE" '{commands:[$cmd],executionTimeout:["1800"]}')
id=$(aws ssm send-command --instance-ids "$INSTANCE_ID" --document-name AWS-RunShellScript \
  --comment "billetera $stage $GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" --timeout-seconds 60 \
  --parameters "$params" --query Command.CommandId --output text)
printf 'SSM %s: %s\n' "$stage" "$id" >> "$GITHUB_STEP_SUMMARY"
for ((attempt=0; attempt<200; attempt++)); do
  if invocation=$(aws ssm get-command-invocation --command-id "$id" --instance-id "$INSTANCE_ID" --output json 2>&1); then
    state=$(jq -er .Status <<< "$invocation")
    case "$state" in
      Success) jq -e '.ResponseCode == 0' <<< "$invocation" >/dev/null; exit ;;
      Pending|InProgress|Delayed) ;;
      *) printf 'SSM %s: %s\n' "$id" "$state" >&2; exit 1 ;;
    esac
  elif [[ "$invocation" != *InvocationDoesNotExist* ]]; then
    echo "No se pudo consultar el comando SSM $id" >&2; exit 1
  fi
  sleep 10
done
echo "Sin confirmación de SSM para $id" >&2
exit 1
