---
title: Cost estimate
nav_order: 5
---

# Cost estimate — 1 vs 10 vs 50 corridors (AWS eu-north-1)

On-demand list prices for eu-north-1 (Stockholm), the Region our AWS project is locked to, taken from the
AWS Price List API on 2026-11-28; 730 h/month, **before** Free-plan credits. AWS bills in USD; € figures
use **€1 ≈ $1.10 (i.e. $ × 0.91)**. Source: [AWS Pricing Calculator estimate for the current
deployment](https://calculator.aws/#/estimate?id=60d9cbfd8dc6c55a864a4b240159c6498eee32f8), Europe
(Stockholm): EC2 t3.micro + 16 GB gp3 $9.22, RDS db.t4g.micro + 20 GB $14.08, S3 $0.35, public IPv4
$3.65 = **$27.30/month**. The 10- and 50-corridor columns apply the same unit prices to the scaled-up
configuration.

A *corridor* = one interchange with four NDW sites and one Luchtmeetnet station. 1 and 10 corridors keep
today's 10-minute (traffic) / 15-minute (NO₂) polling; 50 corridors assumes the ADR-004 scenario of
**5-minute ingestion**.

| Component | Current (1 corridor) | At 10 corridors | At 50 corridors |
|---|---|---|---|
| **Compute** | t3.micro $7.88 + 16 GB gp3 $1.34 + public IPv4 $3.65 = **€11.70** | t3.small $15.77 + gp3 $1.34 + IPv4 $3.65 = **€18.90** | ECS Fargate: API 2 × (0.25 vCPU, 0.5 GB) $19.82 + scheduled ingestion ~$2.20 + ALB ~$23.02 = **€41.00** |
| **Database** | RDS PostgreSQL db.t4g.micro $11.68 + 20 GB gp2 $2.40 = **€12.80** | db.t4g.micro $11.68 + 20 GB $2.40 = **€12.80** | db.t4g.small $24.09 + 100 GB gp2 $12.00 = **€32.85** (Multi-AZ would double this) |
| **Object storage** | S3: <0.01 GB $0.00 + ~18k PUT $0.09 + GET/LIST ~$0.25 = **€0.30** | ~0.05 GB + ~175k PUT $0.88 + GET/LIST ~$2.00 = **€2.60** | ~0.5 GB + ~1.75M PUT $8.76 + GET/LIST ~$6.00 = **€13.45** |
| **Total** | **≈ €25/month** | **≈ €34/month** | **≈ €87/month** |

*Our AWS project is on the Free plan: usage is paid from $100 of credits (valid until 2027-05-28), so the
current deployment costs €0 out of pocket; at the on-demand rate ($27.30/month) the credits last ≈ 3.7 months.*

**Assumptions.**
* **Unit prices:** t3.micro $0.0108/h; db.t4g.micro $0.016/h; gp3 $0.0836 and gp2 $0.12 per GB-month;
  public IPv4 $0.005/h; S3 PUT $0.005 per 1,000.
* **S3 requests:** each poll reads and rewrites one CSV per site, ≈ 17,500 PUTs/month per corridor.
* **Data transfer:** inbound is free, and one NDW download serves every corridor.
* **Row volume:** ~42 M rows/year at 50 corridors, hence 100 GB of database storage.
* **Region:** eu-north-1 rather than the course's eu-west-1 (the project is locked to it). It is about
  5 % cheaper for EC2/RDS and identical for S3.

**Is a single VM still right?** At **10 corridors, yes**: parsing the national NDW feed costs the same
for 4 sites or 40, and a t3.small adds headroom. At **50 corridors, no**: one VM becomes a single point
of failure for 50 locations and every deploy takes them all offline. Fargate behind a load balancer
costs about €22/month more and buys zero-downtime deploys and AZ resilience.
