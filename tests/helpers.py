"""Test helpers: a fake AWS CLI runner and healthy production fixtures. No network, no credentials."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

ACCOUNT = "123456789012"
REGION = "us-west-2"
ZONE_ID = "Z0123456789ABC"
STATE_BUCKET = f"wtfa-tfstate-{ACCOUNT}-{REGION}"
SITE_BUCKET = f"wtfa-site-{ACCOUNT}-{REGION}"
DIST_ID = "E1ABCDEF234567"
DIST_ARN = f"arn:aws:cloudfront::{ACCOUNT}:distribution/{DIST_ID}"
HOST = "wtfa.bermanoc.net"
REDIRECT_HOST = "ltfa.bermanoc.net"

ENV = {"AWS_ACCOUNT_ID": ACCOUNT, "AWS_REGION": REGION, "TF_STATE_BUCKET": STATE_BUCKET,
       "TF_STATE_REGION": REGION}


class AwsFail(Exception):
    def __init__(self, code: str):
        self.code = code


class FakeRunner:
    """Answers `aws <service> <operation> ...` from a dict keyed by "service operation".

    Values: a JSON-able object (stdout), AwsFail(code), or a callable(cmd) -> either of those.
    """

    def __init__(self, responses: dict):
        self.responses = responses
        self.calls: list[list[str]] = []

    def __call__(self, cmd):
        cmd = list(cmd)
        self.calls.append(cmd)
        assert cmd[0] == "aws", cmd
        key = f"{cmd[1]} {cmd[2]}"
        value = self.responses.get(key, AwsFail("UnexpectedCall"))
        if callable(value) and not isinstance(value, AwsFail):
            value = value(cmd)
        if isinstance(value, AwsFail):
            return subprocess.CompletedProcess(cmd, 254, "",
                                               f"An error occurred ({value.code}) when calling the operation: x")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(value) if value is not None else "", "")

    def ops(self) -> list[str]:
        return [f"{c[1]} {c[2]}" for c in self.calls]


def state_bucket_responses() -> dict:
    policy = {"Version": "2012-10-17", "Statement": [
        {"Sid": "DenyInsecureTransport", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
         "Resource": [f"arn:aws:s3:::{STATE_BUCKET}", f"arn:aws:s3:::{STATE_BUCKET}/*"],
         "Condition": {"Bool": {"aws:SecureTransport": "false"}}},
        {"Sid": "DenyStateDeletion", "Effect": "Deny", "Principal": "*",
         "Action": ["s3:DeleteBucket", "s3:DeleteObjectVersion", "s3:PutBucketVersioning",
                    "s3:PutLifecycleConfiguration"],
         "Resource": [f"arn:aws:s3:::{STATE_BUCKET}", f"arn:aws:s3:::{STATE_BUCKET}/*"]}]}
    return {
        "sts get-caller-identity": {"Account": ACCOUNT},
        "s3api head-bucket": None,
        "s3api get-bucket-location": {"LocationConstraint": REGION},
        "s3api get-bucket-versioning": {"Status": "Enabled"},
        "s3api get-bucket-encryption": {"ServerSideEncryptionConfiguration": {"Rules": [
            {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}},
        "s3api get-public-access-block": {"PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True}},
        "s3api get-bucket-ownership-controls": {"OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}},
        "s3api get-bucket-policy": {"Policy": json.dumps(policy)},
    }


def distribution() -> dict:
    return {"Distribution": {"ARN": DIST_ARN, "DistributionConfig": {
        "Enabled": True,
        "Aliases": {"Quantity": 1, "Items": [HOST]},
        "Origins": {"Quantity": 1, "Items": [{"DomainName": f"{SITE_BUCKET}.s3.{REGION}.amazonaws.com",
                                              "OriginAccessControlId": "E2OAC1234567",
                                              "S3OriginConfig": {"OriginAccessIdentity": ""}}]},
        "DefaultCacheBehavior": {"ViewerProtocolPolicy": "redirect-to-https",
                                 "AllowedMethods": {"Quantity": 2, "Items": ["HEAD", "GET"]}},
        "ViewerCertificate": {"ACMCertificateArn": f"arn:aws:acm:us-east-1:{ACCOUNT}:certificate/abc-123",
                              "MinimumProtocolVersion": "TLSv1.2_2021"}}}}


def site_bucket_responses() -> dict:
    policy = {"Version": "2012-10-17", "Statement": [
        {"Sid": "AllowCloudFrontRead", "Effect": "Allow", "Principal": {"Service": "cloudfront.amazonaws.com"},
         "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{SITE_BUCKET}/*",
         "Condition": {"StringEquals": {"AWS:SourceArn": DIST_ARN}}},
        {"Sid": "DenyInsecureTransport", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
         "Resource": [f"arn:aws:s3:::{SITE_BUCKET}", f"arn:aws:s3:::{SITE_BUCKET}/*"],
         "Condition": {"Bool": {"aws:SecureTransport": "false"}}}]}
    r = state_bucket_responses()
    r.update({
        "s3api get-bucket-tagging": {"TagSet": [{"Key": "Project", "Value": "wtfa-site"}]},
        "s3api get-bucket-policy": {"Policy": json.dumps(policy)},
        "cloudfront get-distribution": distribution(),
        "cloudfront create-invalidation": {"Invalidation": {"Id": "I123"}},
        "cloudfront wait": None,
        "s3api put-object": {"ETag": "x"},
        "s3api delete-object": {},
        "s3api get-object": AwsFail("NoSuchKey"),
        "s3api list-objects-v2": {"Contents": []},
        "cloudfront list-distributions": {"DistributionList": {"Items": [
            {"Id": DIST_ID, "Aliases": {"Items": [HOST]}},
            {"Id": "EOTHERDIST0000", "Aliases": {"Items": ["shop.bermanoc.net"]}}]}},
        "s3api head-object": lambda cmd: {"VersionId": "v-" + cmd[cmd.index("--key") + 1]},
        "s3api copy-object": {"CopyObjectResult": {}},
    })
    return r




def deep(obj):
    return copy.deepcopy(obj)
