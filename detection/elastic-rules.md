# Elastic Security 8.19 — DET-01…DET-04

## Prepare app logs
In `web-server-policy` add Custom Logs (Filestream) to System + Nginx; namespace `lab`, dataset `labapp.auth`, path `/var/log/lab-app/auth.json`. Install integration assets first, then generate standalone policy and key. In the generated stream enable NDJSON parser, not multiline; use supported custom configuration field or edit exported stream. Preserve IDs, output_permissions and all other inputs. Example fragment under the stream (not complete policy):

```yaml
paths:
  - /var/log/lab-app/auth.json
parsers:
  - ndjson:
      target: ""
      overwrite_keys: true
      add_error_key: true
```

Verify `@timestamp` corresponds to UTC source timestamp (not ingestion time), `source.ip` is mapped as `ip`, `user.name` and `event.action/outcome/id` as `keyword`, and `event.category` is `keyword` (arrays accepted). Use Dev Tools GET `logs-labapp.auth-lab/_field_caps?fields=@timestamp,source.ip,user.name,event.action,event.outcome,event.category,event.id,trace.id,lab.run_id`. If mappings are not correct, install ECS mappings before tests. See `ecs-mapping.json` for a proposed component template payload; attach it via the integration's `@custom` component hook (inspect matching index template, names differ by package version). Do not overwrite a managed template blindly; if the stream already exists, roll over after fixing mappings. Check that documents are valid and not in a failure store.

## DET-01 — failures (SIEM)
For a strict rolling 60-second span prefer Event Correlation (EQL), indices `logs-labapp.auth-*`:

```eql
sequence by source.ip, user.name with maxspan=60s
  [ authentication where event.action == "user_login" and event.outcome == "failure" ] with runs=5
```

Schedule 1 minute; additional look-back 2 minutes (cover window + ingestion jitter). Severity medium, risk score 47, tag DET-01, optionally T1110 (possible brute force). EQL counts a consecutive sequence of matching failure events; unrelated events do not stop it. No `until` is used, so a success between failures does not reset the count. A Threshold rule grouped by source.ip and user.name, value 5, is an alternative, but an interval + look-back >60s makes its effective query window wider than 60s. Document this distinction if using threshold type in the report. EQL returns sequences, not necessarily every overlapping possible window; alert count may not equal failed attempt count.

## DET-02 — success after failures (SIEM)
Event Correlation (EQL), indices `logs-labapp.auth-*`:

```eql
sequence by source.ip, user.name with maxspan=5m
  [ authentication where event.action == "user_login" and event.outcome == "failure" ] with runs=5
  [ authentication where event.action == "user_login" and event.outcome == "success" ]
```

Schedule 1 minute, additional look-back 6 minutes. Severity high or medium per methodology, tag DET-02. The 5 failures and success must fall within 5 minutes from the first failure. This is a signal for investigation, not proof of compromise. Negative checks: different username/IP; success outside maxspan. T-04 may also trigger DET-01.

## DET-03 — probe (IDS → SIEM)
Use SID 1000003 from `course.rules`. HTTP GET exactly `/lab/probe`, header `X-Lab-Test: course-ids-check` on port 8080. In Elastic Custom query, indices `logs-suricata.eve-*`, KQL:

```kql
rule.id: "1000003"
```

Confirm `rule.id` with Discover, or use `suricata.eve.alert.signature_id: 1000003` if that field is available. Schedule 1 minute + 1 minute look-back. Severity low, tag DET-03. Negative test: GET without header. No credentials on this listener. Do not treat this marker as a real attack.

## DET-04 — SYN rate (IDS → SIEM)
SID 1000004 matches initial SYN flags (ECN flags ignored), towards 10.10.20.10 on any TCP port. Tracks by source; threshold `both` with count 21 in 60 seconds alerts at 21, then limits alerts for the window. Counts packets including retransmissions, not necessarily unique connections. Suricata threshold window semantics are not a precise sliding-window SIEM calculation. Elastic Custom query, indices `logs-suricata.eve-*`, KQL `rule.id: "1000004"`, schedule 1 minute + 1 minute look-back. Medium, tag DET-04. Possible T1046 only if test models service scanning, not simply connection bursts.

## IDS deployment
Copy `course.rules` to `/etc/suricata/rules/course.rules`. In Kali Purple YAML preserve existing ET Open `rule-files` and append absolute path `/etc/suricata/rules/course.rules`. Validate with `sudo suricata -T -c /etc/suricata/suricata.yaml`. Configure permanent AF_PACKET on DMZ only after network setup and enable service. Do not use `-S` for permanent setup: it replaces ET Open. Verify interface and EVE output. The IDS will not see login credentials/results inside HTTPS; DET-01/02 use app logs instead.

Official references:
- https://www.elastic.co/guide/en/elasticsearch/reference/8.19/eql-syntax.html
- https://www.elastic.co/guide/en/security/8.19/rules-ui-create.html
- https://docs.suricata.io/en/suricata-8.0.8/rules/thresholding.html
