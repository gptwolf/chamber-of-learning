"""Heuristic domain assignment for banks that ship no domain tags.

Used only by importers whose upstream has no domain metadata (e.g. Ditectrev). Banks that
carry real domain information always win over this.
"""

from __future__ import annotations

import re

# Ordered: the first domain whose pattern matches wins, so put the distinctive ones first.
_RULES: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        4,
        (
            "cost explorer",
            "billing",
            "budget",
            "pricing",
            "invoice",
            "consolidated",
            "savings plan",
            "reserved instance",
            "free tier",
            "total cost of ownership",
            "tco",
            "support plan",
            "basic support",
            "developer support",
            "business support",
            "enterprise support",
            "technical account manager",
            "tam",
            "cost allocation tag",
            "aws pricing calculator",
            "cost and usage report",
            "marketplace",
            "spot price",
        ),
    ),
    (
        2,
        (
            "shared responsibility",
            "iam",
            "identity and access",
            "mfa",
            "multi-factor",
            "least privilege",
            "encryption",
            "kms",
            "cloudhsm",
            "acm",
            "certificate manager",
            "guardduty",
            "inspector",
            "macie",
            "shield",
            "waf",
            "security group",
            "network acl",
            "compliance",
            "artifact",
            "audit",
            "cloudtrail",
            "root user",
            "access key",
            "secrets manager",
            "firewall",
            "penetration test",
            "ddos",
            "security hub",
            "detective",
            "cognito",
            "sts",
            "principal",
            "policy",
        ),
    ),
    (
        1,
        (
            "well-architected",
            "cloud adoption framework",
            "caf",
            "six advantages",
            "benefit of the aws cloud",
            "economies of scale",
            "capital expense",
            "operational expense",
            "capex",
            "opex",
            "agility",
            "elasticity",
            "scalability",
            "high availability",
            "fault tolerance",
            "migration strategy",
            "rehost",
            "replatform",
            "refactor",
            "cloud computing model",
            "iaas",
            "paas",
            "saas",
            "deployment model",
            "hybrid",
            "on-premises",
        ),
    ),
    (
        3,
        (
            "ec2",
            "s3",
            "rds",
            "dynamodb",
            "lambda",
            "vpc",
            "route 53",
            "cloudfront",
            "elastic load",
            "auto scaling",
            "ebs",
            "efs",
            "fsx",
            "glacier",
            "redshift",
            "aurora",
            "sqs",
            "sns",
            "eventbridge",
            "step functions",
            "ecs",
            "eks",
            "fargate",
            "beanstalk",
            "lightsail",
            "cloudformation",
            "systems manager",
            "snowball",
            "direct connect",
            "transit gateway",
            "global accelerator",
            "availability zone",
            "region",
            "edge location",
            "outposts",
            "sagemaker",
            "glue",
            "athena",
            "kinesis",
            "emr",
            "cli",
            "sdk",
            "management console",
            "storage gateway",
            "datasync",
        ),
    ),
)

_DEFAULT_DOMAIN = 3  # largest domain; the least-wrong fallback


def guess_domain(stem: str, options: list[str] | None = None) -> int:
    """Best-effort domain for an untagged question. Deterministic, never raises."""
    haystack = " ".join([stem, *(options or [])]).lower()
    haystack = re.sub(r"\s+", " ", haystack)
    best: tuple[int, int] | None = None  # (hits, domain)
    for domain, keywords in _RULES:
        hits = sum(1 for kw in keywords if kw in haystack)
        if hits and (best is None or hits > best[0]):
            best = (hits, domain)
    return best[1] if best else _DEFAULT_DOMAIN
