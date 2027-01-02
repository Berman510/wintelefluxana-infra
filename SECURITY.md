# Security policy

## Scope

This policy covers:

- this repository (`Berman510/wintelefluxana-infra`): Terraform, GitHub Actions workflows, scripts and IAM
  templates;
- the live website https://wtfa.bermanoc.net, the redirect name https://ltfa.bermanoc.net and their AWS hosting
  (S3 origin, CloudFront and its function, certificate, DNS records for those hostnames).

The WTFA application (collector, installer, dashboards, releases) has its own policy in
[Berman510/wintelefluxana](https://github.com/Berman510/wintelefluxana/security). Report application issues there.

## Reporting a vulnerability

Please report privately. Do not open a public issue with details.

1. **Preferred:** GitHub private vulnerability reporting. Open the repository's **Security** tab and choose
   **Report a vulnerability** (available once enabled for this repository).
2. **If that option is not available:** open a public issue titled "Security contact request" that contains no
   technical details. The maintainer will reply with a private channel.

Please include:

- what is affected (file and line, workflow, URL or AWS resource type);
- the impact and the preconditions an attacker would need;
- steps to reproduce or a minimal proof of concept;
- any suggested fix;
- whether, and how, you would like to be credited.

Never include real credentials, tokens or other people's data. If you found exposed credentials, say where they
are; do not use them.

## What to expect

This is a single-maintainer project, so responses are best effort:

- acknowledgement within about 7 days;
- an assessment and, for confirmed issues, a fix or mitigation plan as soon as practical;
- credit in the fix or advisory if you want it.

Please give the maintainer reasonable time to fix an issue before disclosing it publicly.

## Out of scope

- denial of service, load or volumetric testing against the site or AWS;
- social engineering, phishing or physical attacks;
- vulnerabilities in third-party services and platforms (AWS, GitHub or others) that are not caused by
  this repository's configuration; report those to the vendor;
- findings that only restate accepted design decisions documented in `docs/security-review.md`
  (for example no WAF or access logging, or the default `*.cloudfront.net` hostname serving the site) without
  showing a concrete impact.

## Safe harbor

Good-faith research that follows this policy is welcome. The maintainer will not pursue legal action for research
that avoids privacy violations, data destruction and service disruption, accesses only what is needed to
demonstrate the issue, and is reported privately as described above.

## No bug bounty

There is no bug bounty or paid reward program.
