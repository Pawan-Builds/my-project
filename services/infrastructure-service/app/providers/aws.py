from __future__ import annotations

import re
import uuid
from typing import Any

import boto3
from botocore.config import Config as BotoConfig

from app.providers.common import resource


class AwsDiscoveryError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _tags(items: list[dict[str, Any]] | None) -> dict[str, str]:
    return {str(item.get("Key", "")): str(item.get("Value", "")) for item in (items or []) if item.get("Key")}


def _limit(items: list[dict], maximum: int) -> list[dict]:
    if len(items) > maximum:
        return items[:maximum]
    return items


def discover(connection: dict[str, Any], *, max_resources: int = 10000) -> list[dict[str, Any]]:
    """Assume a customer-provided read-only role and collect resource metadata only."""
    role_arn = str(connection.get("role_arn") or "")
    external_id = str(connection.get("external_id") or "")
    account_id = str(connection.get("scope_id") or "")
    regions = list(connection.get("regions") or ["ap-south-1"])
    if not re.fullmatch(r"arn:(aws|aws-us-gov|aws-cn):iam::\d{12}:role/.+", role_arn):
        raise AwsDiscoveryError("invalid_role_arn", "Configured AWS role ARN is invalid")
    if not re.fullmatch(r"\d{12}", account_id) or not external_id:
        raise AwsDiscoveryError("invalid_connection", "AWS connection configuration is incomplete")
    if not regions or len(regions) > 20:
        raise AwsDiscoveryError("invalid_regions", "Select between one and twenty AWS regions")

    try:
        base = boto3.Session()
        sts = base.client("sts", config=BotoConfig(connect_timeout=5, read_timeout=15, retries={"max_attempts": 4, "mode": "standard"}))
        assumed = sts.assume_role(
            RoleArn=role_arn,
            RoleSessionName=f"byoc-discovery-{uuid.uuid4().hex[:12]}",
            ExternalId=external_id,
            DurationSeconds=900,
        )
        creds = assumed["Credentials"]
        session = boto3.Session(
            aws_access_key_id=creds["AccessKeyId"],
            aws_secret_access_key=creds["SecretAccessKey"],
            aws_session_token=creds["SessionToken"],
        )
        identity = session.client("sts").get_caller_identity()
        if str(identity.get("Account")) != account_id:
            raise AwsDiscoveryError("account_mismatch", "Assumed role belongs to a different AWS account")
    except AwsDiscoveryError:
        raise
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "assume_role_failed")
        if code in {"AccessDenied", "AccessDeniedException", "InvalidClientTokenId", "ExpiredToken"}:
            raise AwsDiscoveryError("assume_role_denied", "Could not assume the customer read-only role; verify the trust relationship, ExternalId and platform principal") from exc
        raise AwsDiscoveryError("aws_identity_failed", "AWS identity verification failed") from exc

    found: list[dict[str, Any]] = []
    for region in regions:
        if len(found) >= max_resources:
            break
        try:
            ec2 = session.client("ec2", region_name=region, config=BotoConfig(retries={"max_attempts": 4, "mode": "standard"}))
            paginator = ec2.get_paginator("describe_instances")
            for page in paginator.paginate(PaginationConfig={"MaxItems": max_resources}):
                for reservation in page.get("Reservations", []):
                    for item in reservation.get("Instances", []):
                        found.append(resource("aws", "ec2.instance", item.get("InstanceId", "unknown"),
                            next((t.get("Value") for t in item.get("Tags", []) if t.get("Key") == "Name"), item.get("InstanceId", "EC2 instance")),
                            region=region, lifecycle_state=item.get("State", {}).get("Name"), tags=_tags(item.get("Tags")),
                            metadata={"instance_type": item.get("InstanceType"), "vpc_id": item.get("VpcId"), "subnet_id": item.get("SubnetId"), "has_internal_address": bool(item.get("PrivateIpAddress")), "launch_time": str(item.get("LaunchTime", ""))}))
                        if len(found) >= max_resources:
                            break
                    if len(found) >= max_resources:
                        break
                if len(found) >= max_resources:
                    break
            if len(found) < max_resources:
                for page in ec2.get_paginator("describe_vpcs").paginate():
                    for item in page.get("Vpcs", []):
                        found.append(resource("aws", "ec2.vpc", item["VpcId"], item.get("Tags", [{}])[0].get("Value") if item.get("Tags") else item["VpcId"], region=region, lifecycle_state=item.get("State"), tags=_tags(item.get("Tags")), metadata={"cidr_block": item.get("CidrBlock"), "is_default": item.get("IsDefault")}))
                        if len(found) >= max_resources:
                            break
                    if len(found) >= max_resources:
                        break
            if len(found) < max_resources:
                for page in ec2.get_paginator("describe_subnets").paginate():
                    for item in page.get("Subnets", []):
                        found.append(resource("aws", "ec2.subnet", item["SubnetId"], item["SubnetId"], region=region, lifecycle_state="available", tags=_tags(item.get("Tags")), metadata={"vpc_id": item.get("VpcId"), "availability_zone": item.get("AvailabilityZone"), "available_ip_count": item.get("AvailableIpAddressCount")}))
                        if len(found) >= max_resources:
                            break
                    if len(found) >= max_resources:
                        break
            if len(found) < max_resources:
                for page in ec2.get_paginator("describe_security_groups").paginate():
                    for item in page.get("SecurityGroups", []):
                        found.append(resource("aws", "ec2.security_group", item["GroupId"], item.get("GroupName", item["GroupId"]), region=region, lifecycle_state="present", tags=_tags(item.get("Tags")), metadata={"vpc_id": item.get("VpcId"), "description": item.get("Description")}))
                        if len(found) >= max_resources:
                            break
                    if len(found) >= max_resources:
                        break
        except Exception as exc:
            # Partial discovery is allowed only for a region that explicitly denies one service API.
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "aws_region_discovery_failed")
            if code in {"UnauthorizedOperation", "AccessDenied", "AccessDeniedException", "AuthFailure"}:
                raise AwsDiscoveryError("aws_access_denied", f"EC2 discovery permission is missing in {region}") from exc
            if code not in {"OptInRequired", "InvalidAction"}:
                raise AwsDiscoveryError("aws_region_discovery_failed", f"Read-only discovery failed in {region} ({code})") from exc

        if len(found) < max_resources:
            try:
                rds = session.client("rds", region_name=region, config=BotoConfig(connect_timeout=5, read_timeout=30, retries={"max_attempts": 4, "mode": "standard"}))
                for page in rds.get_paginator("describe_db_instances").paginate():
                    for item in page.get("DBInstances", []):
                        arn = item.get("DBInstanceArn") or item.get("DBInstanceIdentifier", "unknown")
                        found.append(resource("aws", "rds.db_instance", arn, item.get("DBInstanceIdentifier", arn), region=region, lifecycle_state=item.get("DBInstanceStatus"), metadata={"engine": item.get("Engine"), "engine_version": item.get("EngineVersion"), "instance_class": item.get("DBInstanceClass"), "multi_az": item.get("MultiAZ"), "publicly_accessible": item.get("PubliclyAccessible")}))
                        if len(found) >= max_resources:
                            break
                    if len(found) >= max_resources:
                        break
            except Exception as exc:
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", "rds_discovery_failed")
                if code in {"AccessDenied", "AccessDeniedException"}:
                    raise AwsDiscoveryError("aws_access_denied", f"RDS discovery permission is missing in {region}") from exc
                if code not in {"InvalidAction", "OptInRequired"}:
                    raise AwsDiscoveryError("rds_discovery_failed", f"RDS discovery failed in {region} ({code})") from exc
        if len(found) < max_resources:
            try:
                eks = session.client("eks", region_name=region, config=BotoConfig(connect_timeout=5, read_timeout=30, retries={"max_attempts": 4, "mode": "standard"}))
                token = None
                while len(found) < max_resources:
                    args = {"maxResults": 100}
                    if token:
                        args["nextToken"] = token
                    response = eks.list_clusters(**args)
                    for name in response.get("clusters", []):
                        info = eks.describe_cluster(name=name).get("cluster", {})
                        found.append(resource("aws", "eks.cluster", info.get("arn", name), name, region=region, lifecycle_state=info.get("status"), tags=info.get("tags", {}), metadata={"version": info.get("version"), "platform_version": info.get("platformVersion"), "endpoint_present": bool(info.get("endpoint"))}))
                        if len(found) >= max_resources:
                            break
                    token = response.get("nextToken")
                    if not token:
                        break
            except Exception as exc:
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", "eks_discovery_failed")
                if code in {"AccessDenied", "AccessDeniedException"}:
                    raise AwsDiscoveryError("aws_access_denied", f"EKS discovery permission is missing in {region}") from exc
                if code not in {"InvalidAction", "OptInRequired"}:
                    raise AwsDiscoveryError("eks_discovery_failed", f"EKS discovery failed in {region} ({code})") from exc
        if len(found) < max_resources:
            try:
                ecs = session.client("ecs", region_name=region, config=BotoConfig(connect_timeout=5, read_timeout=30, retries={"max_attempts": 4, "mode": "standard"}))
                cluster_arns: list[str] = []
                for page in ecs.get_paginator("list_clusters").paginate():
                    cluster_arns.extend(page.get("clusterArns", []))
                    if len(cluster_arns) >= max_resources:
                        cluster_arns = cluster_arns[:max_resources]
                        break
                for start in range(0, len(cluster_arns), 100):
                    described = ecs.describe_clusters(clusters=cluster_arns[start:start + 100]).get("clusters", [])
                    for item in described:
                        arn = item.get("clusterArn") or item.get("clusterName", "unknown")
                        found.append(resource("aws", "ecs.cluster", arn, item.get("clusterName", arn), region=region, lifecycle_state=item.get("status"), metadata={"running_tasks": item.get("runningTasksCount"), "services": item.get("activeServicesCount"), "registered_instances": item.get("registeredContainerInstancesCount")}))
                        if len(found) >= max_resources:
                            break
                    if len(found) >= max_resources:
                        break
            except Exception as exc:
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", "ecs_discovery_failed")
                if code in {"AccessDenied", "AccessDeniedException"}:
                    raise AwsDiscoveryError("aws_access_denied", f"ECS discovery permission is missing in {region}") from exc
                if code not in {"InvalidAction", "OptInRequired"}:
                    raise AwsDiscoveryError("ecs_discovery_failed", f"ECS discovery failed in {region} ({code})") from exc

    if len(found) < max_resources:
        try:
            s3 = session.client("s3", config=BotoConfig(connect_timeout=5, read_timeout=30, retries={"max_attempts": 4, "mode": "standard"}))
            for page in s3.get_paginator("list_buckets").paginate(PaginationConfig={"MaxItems": max_resources}):
                for bucket in page.get("Buckets", []):
                    name = bucket["Name"]
                    try:
                        loc = s3.get_bucket_location(Bucket=name).get("LocationConstraint") or "us-east-1"
                    except Exception:
                        loc = "unknown"
                    found.append(resource("aws", "s3.bucket", f"arn:aws:s3:::{name}", name, region=loc, lifecycle_state="present", metadata={"creation_date": str(bucket.get("CreationDate", ""))}))
                    if len(found) >= max_resources:
                        break
                if len(found) >= max_resources:
                    break
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "s3_discovery_failed")
            if code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
                raise AwsDiscoveryError("aws_access_denied", "S3 discovery permission is missing") from exc
            raise AwsDiscoveryError("s3_discovery_failed", f"S3 discovery failed ({code})") from exc

    return _limit(found, max_resources)
