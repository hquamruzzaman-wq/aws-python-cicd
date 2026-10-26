"""Generate reviewable CloudFormation JSON using only the Python standard library."""
import json
from pathlib import Path

R = lambda name: {"Ref": name}
G = lambda name, attr: {"Fn::GetAtt": [name, attr]}
S = lambda text: {"Fn::Sub": text}

def template(description):
    return {"AWSTemplateFormatVersion": "2010-09-09", "Description": description,
            "Parameters": {}, "Resources": {}, "Outputs": {}}

def add(t, name, typ, properties, **extra):
    t["Resources"][name] = {"Type": typ, "Properties": properties, **extra}
    return R(name)

def output(t, name, value):
    t["Outputs"][name] = {"Value": value}

def param(t, name, typ="String", **kwargs):
    t["Parameters"][name] = {"Type": typ, **kwargs}
    return R(name)

def statement(actions, resources, **extra):
    return {"Effect": "Allow", "Action": actions, "Resource": resources, **extra}

def role(t, name, service, statements):
    resource = add(t, name, "AWS::IAM::Role", {
        "AssumeRolePolicyDocument": {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Principal": {"Service": service}, "Action": "sts:AssumeRole"}]},
        "Policies": [{"PolicyName": "ScopedAccess", "PolicyDocument": {
            "Version": "2012-10-17", "Statement": statements}}]})
    if not statements:
        t["Resources"][name]["Properties"].pop("Policies")
    return resource


def network():
    t = template("Two AZ network with private workloads and one NAT gateway per AZ")
    vpc = add(t, "Vpc", "AWS::EC2::VPC", {"CidrBlock":"10.42.0.0/16", "EnableDnsSupport":True,
        "EnableDnsHostnames":True, "Tags":[{"Key":"Name","Value":S("${AWS::StackName}")}]})
    igw = add(t, "Gateway", "AWS::EC2::InternetGateway", {})
    add(t, "GatewayAttachment", "AWS::EC2::VPCGatewayAttachment", {"VpcId":vpc,"InternetGatewayId":igw})
    public=[]; private=[]
    for n in (0,1):
        letter = "AB"[n]
        az = {"Fn::Select":[n, {"Fn::GetAZs":""}]}
        pub = add(t,"Public"+letter,"AWS::EC2::Subnet", {"VpcId":vpc,"CidrBlock":f"10.42.{n}.0/24",
            "AvailabilityZone":az,"MapPublicIpOnLaunch":False})
        priv = add(t,"Private"+letter,"AWS::EC2::Subnet", {"VpcId":vpc,"CidrBlock":f"10.42.{n+10}.0/24",
            "AvailabilityZone":az,"MapPublicIpOnLaunch":False})
        public.append(pub); private.append(priv)
        prt = add(t,"PublicRoutes"+letter,"AWS::EC2::RouteTable", {"VpcId":vpc})
        add(t,"PublicAssociation"+letter,"AWS::EC2::SubnetRouteTableAssociation", {"SubnetId":pub,"RouteTableId":prt})
        add(t,"InternetRoute"+letter,"AWS::EC2::Route", {"RouteTableId":prt,"DestinationCidrBlock":"0.0.0.0/0",
            "GatewayId":igw}, DependsOn="GatewayAttachment")
        eip = add(t,"NatAddress"+letter,"AWS::EC2::EIP", {"Domain":"vpc"}, DependsOn="GatewayAttachment")
        nat = add(t,"Nat"+letter,"AWS::EC2::NatGateway", {"AllocationId":G("NatAddress"+letter,"AllocationId"),"SubnetId":pub})
        rt = add(t,"PrivateRoutes"+letter,"AWS::EC2::RouteTable", {"VpcId":vpc})
        add(t,"PrivateAssociation"+letter,"AWS::EC2::SubnetRouteTableAssociation", {"SubnetId":priv,"RouteTableId":rt})
        add(t,"PrivateRoute"+letter,"AWS::EC2::Route", {"RouteTableId":rt,"DestinationCidrBlock":"0.0.0.0/0","NatGatewayId":nat})
    add(t,"S3Endpoint","AWS::EC2::VPCEndpoint", {"VpcId":vpc,"VpcEndpointType":"Gateway",
        "ServiceName":S("com.amazonaws.${AWS::Region}.s3"),"RouteTableIds":[R("PrivateRoutesA"),R("PrivateRoutesB")]})
    logs = add(t,"FlowLogs","AWS::Logs::LogGroup", {"RetentionInDays":30})
    role(t,"FlowRole","vpc-flow-logs.amazonaws.com", [statement(["logs:CreateLogStream","logs:PutLogEvents","logs:DescribeLogStreams"],G("FlowLogs","Arn"))])
    add(t,"VpcFlowLog","AWS::EC2::FlowLog", {"ResourceId":vpc,"ResourceType":"VPC","TrafficType":"ALL",
        "LogDestinationType":"cloud-watch-logs","LogGroupName":logs,"DeliverLogsPermissionArn":G("FlowRole","Arn")})
    output(t,"VpcId",vpc)
    output(t,"PublicSubnets",{"Fn::Join":[",",public]})
    output(t,"PrivateSubnets",{"Fn::Join":[",",private]})
    return t


def foundation():
    t=template("Retained immutable ECR repository for Python release images")
    name=param(t,"RepositoryName", Default="python-api-images", AllowedPattern="[a-z][a-z0-9-]{2,80}")
    repo=add(t,"Images","AWS::ECR::Repository", {"RepositoryName":name,"ImageTagMutability":"IMMUTABLE",
        "EncryptionConfiguration":{"EncryptionType":"AES256"},
        "ImageScanningConfiguration":{"ScanOnPush":True}},DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    output(t,"RepositoryName",repo);output(t,"RepositoryUri",G("Images","RepositoryUri"));output(t,"RepositoryArn",G("Images","Arn"))
    return t


def platform():
    t=template("Python API on Fargate with release gates and digest promotion through CodePipeline")
    for name,typ in (("VpcId","AWS::EC2::VPC::Id"),("PublicSubnets","List<AWS::EC2::Subnet::Id>"),
                     ("PrivateSubnets","List<AWS::EC2::Subnet::Id>"),("HostedZoneId","AWS::Route53::HostedZone::Id")):
        param(t,name,typ)
    param(t,"Project",Default="python-api",AllowedPattern="[a-z][a-z0-9-]{2,20}")
    param(t,"VpcCidr",Default="10.42.0.0/16")
    param(t,"RepositoryName",AllowedPattern="[a-z][a-z0-9-]{2,80}")
    param(t,"InitialImage",AllowedPattern=".+@sha256:[0-9a-f]{64}")
    param(t,"PythonBase",AllowedPattern=".+@sha256:[0-9a-f]{64}")
    param(t,"ConnectionArn",AllowedPattern="arn:aws:code(star-)?connections:.+:connection/.+")
    param(t,"GitHubRepository",AllowedPattern="[^/]+/[^/]+")
    param(t,"CertificateArn",AllowedPattern="arn:aws:acm:.+:certificate/.+")
    for name in ("StagingDomain","ProductionDomain","AlarmEmail"):
        param(t,name)
    project=R("Project")
    repo_arn=S("arn:${AWS::Partition}:ecr:${AWS::Region}:${AWS::AccountId}:repository/${RepositoryName}")
    repo_uri=S("${AWS::AccountId}.dkr.ecr.${AWS::Region}.${AWS::URLSuffix}/${RepositoryName}")
    notification_key=add(t,"NotificationsKey","AWS::KMS::Key", {"EnableKeyRotation":True,"KeyPolicy":{
        "Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":S("arn:${AWS::Partition}:iam::${AWS::AccountId}:root")},
            "Action":"kms:*","Resource":"*"},
            {"Effect":"Allow","Principal":{"Service":["events.amazonaws.com","cloudwatch.amazonaws.com"]},
             "Action":["kms:Decrypt","kms:GenerateDataKey"],"Resource":"*"}]}},DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    topic=add(t,"Notifications","AWS::SNS::Topic", {"KmsMasterKeyId":G("NotificationsKey","Arn"),
        "Subscription":[{"Protocol":"email","Endpoint":R("AlarmEmail")}]})
    # Account root delegation permits IAM policies to grant access to this key.
    key=add(t,"ArtifactsKey","AWS::KMS::Key", {"EnableKeyRotation":True,"KeyPolicy":{
        "Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":S("arn:${AWS::Partition}:iam::${AWS::AccountId}:root")},
        "Action":"kms:*","Resource":"*"}]}},DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    bucket=add(t,"Artifacts","AWS::S3::Bucket", {"PublicAccessBlockConfiguration":{
        "BlockPublicAcls":True,"BlockPublicPolicy":True,"IgnorePublicAcls":True,"RestrictPublicBuckets":True},
        "VersioningConfiguration":{"Status":"Enabled"},
        "BucketEncryption":{"ServerSideEncryptionConfiguration":[{"BucketKeyEnabled":True,
            "ServerSideEncryptionByDefault":{"SSEAlgorithm":"aws:kms","KMSMasterKeyID":G("ArtifactsKey","Arn")}}]},
        "LifecycleConfiguration":{"Rules":[{"Id":"ExpireOldArtifacts","Status":"Enabled","ExpirationInDays":90,
            "NoncurrentVersionExpiration":{"NoncurrentDays":90}}]}},DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    add(t,"ArtifactsPolicy","AWS::S3::BucketPolicy", {"Bucket":bucket,"PolicyDocument":{
        "Version":"2012-10-17","Statement":[{"Effect":"Deny","Principal":"*","Action":"s3:*",
        "Resource":[G("Artifacts","Arn"),S("${Artifacts.Arn}/*")],"Condition":{"Bool":{"aws:SecureTransport":"false"}}}]}})
    access_bucket=add(t,"AlbAccessLogs","AWS::S3::Bucket", {"PublicAccessBlockConfiguration":{
        "BlockPublicAcls":True,"BlockPublicPolicy":True,"IgnorePublicAcls":True,"RestrictPublicBuckets":True},
        "BucketEncryption":{"ServerSideEncryptionConfiguration":[{"ServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]},
        "LifecycleConfiguration":{"Rules":[{"Id":"ExpireLogs","Status":"Enabled","ExpirationInDays":90}]}},
        DeletionPolicy="Retain",UpdateReplacePolicy="Retain")
    add(t,"AlbLogPolicy","AWS::S3::BucketPolicy", {"Bucket":access_bucket,"PolicyDocument":{
        "Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"logdelivery.elasticloadbalancing.amazonaws.com"},
        "Action":"s3:PutObject","Resource":S("${AlbAccessLogs.Arn}/alb/AWSLogs/${AWS::AccountId}/*")},
        {"Effect":"Deny","Principal":"*","Action":"s3:*","Resource":[G("AlbAccessLogs","Arn"),S("${AlbAccessLogs.Arn}/*")],
        "Condition":{"Bool":{"aws:SecureTransport":"false"}}}]}})
    cluster=add(t,"Cluster","AWS::ECS::Cluster", {"ClusterName":S("${Project}-cluster"),
        "ClusterSettings":[{"Name":"containerInsights","Value":"enabled"}]})
    role(t,"TaskRole","ecs-tasks.amazonaws.com", [])
    log_arns=[]
    for env in ("Staging","Production"):
        add(t,env+"Logs","AWS::Logs::LogGroup", {"LogGroupName":S("/ecs/${Project}/"+env.lower()),"RetentionInDays":30})
        log_arns.append(G(env+"Logs","Arn"))
    role(t,"ExecutionRole","ecs-tasks.amazonaws.com", [
        statement("ecr:GetAuthorizationToken","*"),
        statement(["ecr:BatchGetImage","ecr:GetDownloadUrlForLayer","ecr:BatchCheckLayerAvailability"],repo_arn),
        statement(["logs:CreateLogStream","logs:PutLogEvents"],log_arns)])
    for env,domain in (("Staging","StagingDomain"),("Production","ProductionDomain")):
        sg=add(t,env+"AlbSg","AWS::EC2::SecurityGroup", {"VpcId":R("VpcId"),"GroupDescription":env+" HTTPS ingress",
            "SecurityGroupIngress":[{"IpProtocol":"tcp","FromPort":443,"ToPort":443,"CidrIp":"0.0.0.0/0"},
                                      {"IpProtocol":"tcp","FromPort":80,"ToPort":80,"CidrIp":"0.0.0.0/0"}],
            "SecurityGroupEgress":[{"IpProtocol":"tcp","FromPort":8080,"ToPort":8080,"CidrIp":R("VpcCidr")}]})
        task_sg=add(t,env+"TaskSg","AWS::EC2::SecurityGroup", {"VpcId":R("VpcId"),"GroupDescription":env+" private tasks",
            "SecurityGroupIngress":[{"IpProtocol":"tcp","FromPort":8080,"ToPort":8080,"SourceSecurityGroupId":sg}],
            "SecurityGroupEgress":[{"IpProtocol":"tcp","FromPort":443,"ToPort":443,"CidrIp":"0.0.0.0/0"}]})
        alb=add(t,env+"Alb","AWS::ElasticLoadBalancingV2::LoadBalancer", {"Scheme":"internet-facing","Type":"application",
            "Subnets":R("PublicSubnets"),"SecurityGroups":[sg],"LoadBalancerAttributes":[
                {"Key":"routing.http.drop_invalid_header_fields.enabled","Value":"true"},
                {"Key":"routing.http.desync_mitigation_mode","Value":"strictest"},
                {"Key":"access_logs.s3.enabled","Value":"true"},{"Key":"access_logs.s3.bucket","Value":access_bucket},
                {"Key":"access_logs.s3.prefix","Value":"alb"}]},DependsOn="AlbLogPolicy")
        tg=add(t,env+"Targets","AWS::ElasticLoadBalancingV2::TargetGroup", {"VpcId":R("VpcId"),"TargetType":"ip",
            "Port":8080,"Protocol":"HTTP","HealthCheckPath":"/health/ready","HealthCheckIntervalSeconds":15,
            "HealthyThresholdCount":2,"UnhealthyThresholdCount":3,"Matcher":{"HttpCode":"200"},
            "TargetGroupAttributes":[{"Key":"deregistration_delay.timeout_seconds","Value":"30"}]})
        listener=add(t,env+"Https","AWS::ElasticLoadBalancingV2::Listener", {"LoadBalancerArn":alb,"Port":443,
            "Protocol":"HTTPS","SslPolicy":"ELBSecurityPolicy-TLS13-1-2-2021-06","Certificates":[{"CertificateArn":R("CertificateArn")}],
            "DefaultActions":[{"Type":"forward","TargetGroupArn":tg}]})
        add(t,env+"Redirect","AWS::ElasticLoadBalancingV2::Listener", {"LoadBalancerArn":alb,"Port":80,"Protocol":"HTTP",
            "DefaultActions":[{"Type":"redirect","RedirectConfig":{"Protocol":"HTTPS","Port":"443","StatusCode":"HTTP_301"}}]})
        add(t,env+"Dns","AWS::Route53::RecordSet", {"HostedZoneId":R("HostedZoneId"),"Name":R(domain),"Type":"A",
            "AliasTarget":{"DNSName":G(env+"Alb","DNSName"),"HostedZoneId":G(env+"Alb","CanonicalHostedZoneID"),"EvaluateTargetHealth":True}})
        td=add(t,env+"Task","AWS::ECS::TaskDefinition", {"Family":S("${Project}-"+env.lower()),"Cpu":"512","Memory":"1024",
            "NetworkMode":"awsvpc","RequiresCompatibilities":["FARGATE"],"ExecutionRoleArn":G("ExecutionRole","Arn"),
            "TaskRoleArn":G("TaskRole","Arn"),"RuntimePlatform":{"CpuArchitecture":"X86_64","OperatingSystemFamily":"LINUX"},
            "Volumes":[{"Name":"tmp"}],"ContainerDefinitions":[{"Name":"api","Image":R("InitialImage"),"Essential":True,
                "User":"10001:10001","ReadonlyRootFilesystem":True,"PortMappings":[{"ContainerPort":8080}],
                "MountPoints":[{"SourceVolume":"tmp","ContainerPath":"/tmp","ReadOnly":False}],
                "LinuxParameters":{"Capabilities":{"Drop":["ALL"]}},"StopTimeout":30,
                "Environment":[{"Name":"APP_ENV","Value":env.lower()}],
                "HealthCheck":{"Command":["CMD-SHELL","python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health/ready', timeout=3)\""],
                    "Interval":30,"Timeout":5,"Retries":3,"StartPeriod":20},
                "LogConfiguration":{"LogDriver":"awslogs","Options":{"awslogs-group":R(env+"Logs"),
                    "awslogs-region":R("AWS::Region"),"awslogs-stream-prefix":"api"}}}]})
        # Metric alarm failures also participate in ECS deployment rollback.
        error_alarm=add(t,env+"Errors","AWS::CloudWatch::Alarm", {"AlarmName":S("${Project}-"+env.lower()+"-target-5xx"),
            "Namespace":"AWS/ApplicationELB","MetricName":"HTTPCode_Target_5XX_Count","Statistic":"Sum","Period":60,
            "EvaluationPeriods":3,"DatapointsToAlarm":2,"Threshold":5,"ComparisonOperator":"GreaterThanOrEqualToThreshold",
            "TreatMissingData":"notBreaching","Dimensions":[{"Name":"LoadBalancer","Value":G(env+"Alb","LoadBalancerFullName")},
            {"Name":"TargetGroup","Value":G(env+"Targets","TargetGroupFullName")}],"AlarmActions":[topic]})
        add(t,env+"Service","AWS::ECS::Service", {"ServiceName":S("${Project}-"+env.lower()),"Cluster":cluster,
            "TaskDefinition":td,"DesiredCount":2,"LaunchType":"FARGATE","PlatformVersion":"LATEST",
            "EnableECSManagedTags":True,"PropagateTags":"SERVICE","HealthCheckGracePeriodSeconds":60,
            "DeploymentConfiguration":{"MinimumHealthyPercent":100,"MaximumPercent":200,
                "DeploymentCircuitBreaker":{"Enable":True,"Rollback":True},
                "Alarms":{"AlarmNames":[error_alarm],"Enable":True,"Rollback":True}},
            "NetworkConfiguration":{"AwsvpcConfiguration":{"AssignPublicIp":"DISABLED","Subnets":R("PrivateSubnets"),"SecurityGroups":[task_sg]}},
            "LoadBalancers":[{"ContainerName":"api","ContainerPort":8080,"TargetGroupArn":tg}]},DependsOn=env+"Https")
        scaling=add(t,env+"Scaling","AWS::ApplicationAutoScaling::ScalableTarget", {
            "ServiceNamespace":"ecs","ScalableDimension":"ecs:service:DesiredCount","MinCapacity":2,"MaxCapacity":6,
            "ResourceId":S("service/${Cluster}/${"+env+"Service.Name}")})
        add(t,env+"ScalePolicy","AWS::ApplicationAutoScaling::ScalingPolicy", {"PolicyName":S("${Project}-"+env.lower()+"-cpu"),
            "PolicyType":"TargetTrackingScaling","ScalingTargetId":scaling,
            "TargetTrackingScalingPolicyConfiguration":{"TargetValue":60,"ScaleInCooldown":120,"ScaleOutCooldown":60,
                "PredefinedMetricSpecification":{"PredefinedMetricType":"ECSServiceAverageCPUUtilization"}}})
        add(t,env+"Unhealthy","AWS::CloudWatch::Alarm", {"Namespace":"AWS/ApplicationELB","MetricName":"UnHealthyHostCount",
            "Statistic":"Maximum","Period":60,"EvaluationPeriods":3,"Threshold":1,"ComparisonOperator":"GreaterThanOrEqualToThreshold",
            "TreatMissingData":"breaching","Dimensions":[{"Name":"LoadBalancer","Value":G(env+"Alb","LoadBalancerFullName")},
                {"Name":"TargetGroup","Value":G(env+"Targets","TargetGroupFullName")}],"AlarmActions":[topic]})
        waf=add(t,env+"Waf","AWS::WAFv2::WebACL", {"Scope":"REGIONAL","DefaultAction":{"Allow":{}},
            "VisibilityConfig":{"CloudWatchMetricsEnabled":True,"SampledRequestsEnabled":True,"MetricName":env+"Waf"},
            "Rules":[{"Name":"CommonRules","Priority":0,"OverrideAction":{"None":{}},
                "Statement":{"ManagedRuleGroupStatement":{"VendorName":"AWS","Name":"AWSManagedRulesCommonRuleSet"}},
                "VisibilityConfig":{"CloudWatchMetricsEnabled":True,"SampledRequestsEnabled":True,"MetricName":env+"Common"}},
                {"Name":"RateLimit","Priority":1,"Action":{"Block":{}},"Statement":{"RateBasedStatement":{"Limit":2000,"AggregateKeyType":"IP"}},
                "VisibilityConfig":{"CloudWatchMetricsEnabled":True,"SampledRequestsEnabled":True,"MetricName":env+"Rate"}}]})
        add(t,env+"WafAssociation","AWS::WAFv2::WebACLAssociation", {"ResourceArn":alb,"WebACLArn":G(env+"Waf","Arn")})
        output(t,env+"Url",S("https://${"+domain+"}"));output(t,env+"ServiceName",G(env+"Service","Name"))
    # Build roles are separate from ECS deploy permissions. Test projects cannot deploy.
    artifact_access=[statement(["s3:GetObject","s3:GetObjectVersion","s3:PutObject"],S("${Artifacts.Arn}/*")),
        statement(["s3:GetBucketLocation","s3:GetBucketVersioning","s3:ListBucket"],G("Artifacts","Arn")),
        statement(["kms:Decrypt","kms:Encrypt","kms:GenerateDataKey","kms:DescribeKey"],G("ArtifactsKey","Arn"))]
    for name in ("Build","StagingTest","ProductionTest"):
        add(t,name+"BuildLogs","AWS::Logs::LogGroup", {"LogGroupName":S("/aws/codebuild/${Project}-"+name.lower()),"RetentionInDays":30})
    build_access=artifact_access+[
        statement(["logs:CreateLogStream","logs:PutLogEvents"],G("BuildBuildLogs","Arn")),
        statement("ecr:GetAuthorizationToken","*"),
        statement(["ecr:BatchCheckLayerAvailability","ecr:GetDownloadUrlForLayer","ecr:BatchGetImage","ecr:InitiateLayerUpload",
            "ecr:UploadLayerPart","ecr:CompleteLayerUpload","ecr:PutImage","ecr:DescribeImages","ecr:DescribeImageScanFindings"],repo_arn)]
    role(t,"BuildRole","codebuild.amazonaws.com",build_access)
    build=add(t,"BuildProject","AWS::CodeBuild::Project", {"Name":S("${Project}-build"),"ServiceRole":G("BuildRole","Arn"),
        "EncryptionKey":G("ArtifactsKey","Arn"),"TimeoutInMinutes":30,"Artifacts":{"Type":"CODEPIPELINE"},
        "Source":{"Type":"CODEPIPELINE","BuildSpec":"buildspec.yml"},
        "LogsConfig":{"CloudWatchLogs":{"Status":"ENABLED","GroupName":R("BuildBuildLogs")}},
        "Environment":{"Type":"LINUX_CONTAINER","ComputeType":"BUILD_GENERAL1_SMALL","Image":"aws/codebuild/standard:7.0","PrivilegedMode":True,
            "EnvironmentVariables":[{"Name":"ECR_URI","Value":repo_uri},{"Name":"ECR_NAME","Value":R("RepositoryName")},
                {"Name":"PYTHON_BASE","Value":R("PythonBase")} ]}})
    for env in ("Staging","Production"):
        name=env+"Test"
        role(t,name+"Role","codebuild.amazonaws.com",artifact_access+[
            statement(["logs:CreateLogStream","logs:PutLogEvents"],G(name+"BuildLogs","Arn"))])
        add(t,name+"Project","AWS::CodeBuild::Project", {"Name":S("${Project}-"+name.lower()),"ServiceRole":G(name+"Role","Arn"),
            "EncryptionKey":G("ArtifactsKey","Arn"),"TimeoutInMinutes":10,"Artifacts":{"Type":"CODEPIPELINE"},
            "Source":{"Type":"CODEPIPELINE","BuildSpec":"buildspec-smoke.yml"},
            "LogsConfig":{"CloudWatchLogs":{"Status":"ENABLED","GroupName":R(name+"BuildLogs")}},
            "Environment":{"Type":"LINUX_CONTAINER","ComputeType":"BUILD_GENERAL1_SMALL","Image":"aws/codebuild/standard:7.0","PrivilegedMode":False,
                "EnvironmentVariables":[{"Name":"SERVICE_URL","Value":S("https://${"+env+"Domain}")},
                    {"Name":"APP_ENV","Value":env.lower()}]}})
    # ECS register/describe APIs require wildcard resources. UpdateService remains scoped.
    pipeline_access=artifact_access+[
        statement(["codeconnections:UseConnection","codestar-connections:UseConnection"],R("ConnectionArn")),
        statement(["codebuild:StartBuild","codebuild:BatchGetBuilds"],[G(n+"Project","Arn") for n in ("Build","StagingTest","ProductionTest")]),
        statement(["ecs:DescribeServices","ecs:UpdateService"],[R("StagingService"),R("ProductionService")]),
        statement(["ecs:DescribeTaskDefinition","ecs:RegisterTaskDefinition"],"*"),
        statement("ecs:TagResource",[S("arn:${AWS::Partition}:ecs:${AWS::Region}:${AWS::AccountId}:task-definition/${Project}-staging:*"),
            S("arn:${AWS::Partition}:ecs:${AWS::Region}:${AWS::AccountId}:task-definition/${Project}-production:*")],
            Condition={"StringEquals":{"ecs:CreateAction":"RegisterTaskDefinition"}}),
        statement("iam:PassRole",[G("TaskRole","Arn"),G("ExecutionRole","Arn")],
            Condition={"StringEquals":{"iam:PassedToService":["ecs-tasks.amazonaws.com","ecs.amazonaws.com"]}}),
        statement("sns:Publish",topic),statement(["kms:GenerateDataKey*","kms:Decrypt"],G("NotificationsKey","Arn"))]
    role(t,"PipelineRole","codepipeline.amazonaws.com",pipeline_access)
    def action(name,category,provider,config,inputs=(),outputs=(),namespace=None):
        a={"Name":name,"ActionTypeId":{"Category":category,"Owner":"AWS","Provider":provider,"Version":"1"},
           "Configuration":config,"RunOrder":1,"InputArtifacts":[{"Name":n} for n in inputs],"OutputArtifacts":[{"Name":n} for n in outputs]}
        if namespace: a["Namespace"]=namespace
        return a
    stages=[{"Name":"Source","Actions":[action("GitHub","Source","CodeStarSourceConnection",{
        "ConnectionArn":R("ConnectionArn"),"FullRepositoryId":R("GitHubRepository"),"BranchName":"main",
        "DetectChanges":"true","OutputArtifactFormat":"CODE_ZIP"},outputs=("Source",),namespace="SourceVars")]},
        {"Name":"BuildAndScan","Actions":[action("Build","Build","CodeBuild",{"ProjectName":build},("Source",),("Release",))]}]
    for env in ("Staging","Production"):
        if env=="Production":
            stages.append({"Name":"ApproveProduction","Actions":[action("Approve","Approval","Manual",{
                "NotificationArn":topic,"ExternalEntityLink":S("https://${StagingDomain}/version"),
                "CustomData":"Review staging smoke logs and Release/release.json; approve the exact image digest and commit."})]})
        stages.extend([{"Name":"Deploy"+env,"Actions":[action("Deploy","Deploy","ECS",{
            "ClusterName":cluster,"ServiceName":G(env+"Service","Name"),"FileName":"imagedefinitions.json","DeploymentTimeout":"15"},("Release",))]},
            {"Name":"Verify"+env,"Actions":[action("Smoke","Build","CodeBuild",{
                "ProjectName":R(env+"TestProject"),"PrimarySource":"Source"},("Source","Release"))]}])
    pipeline=add(t,"Pipeline","AWS::CodePipeline::Pipeline", {"Name":S("${Project}-release"),"RoleArn":G("PipelineRole","Arn"),
        "PipelineType":"V2","ExecutionMode":"QUEUED","RestartExecutionOnUpdate":False,
        "ArtifactStore":{"Type":"S3","Location":bucket,"EncryptionKey":{"Type":"KMS","Id":G("ArtifactsKey","Arn")}},"Stages":stages})
    # Dedicated SNS topic policy permits native EventBridge and CloudWatch publishing.
    add(t,"NotificationsPolicy","AWS::SNS::TopicPolicy", {"Topics":[topic],"PolicyDocument":{"Version":"2012-10-17","Statement":[{
        "Effect":"Allow","Principal":{"Service":["events.amazonaws.com","cloudwatch.amazonaws.com"]},"Action":"sns:Publish","Resource":topic,
        }]}})
    add(t,"PipelineFailures","AWS::Events::Rule", {"EventPattern":{"source":["aws.codepipeline"],
        "detail-type":["CodePipeline Pipeline Execution State Change"],"detail":{"pipeline":[pipeline],"state":["FAILED","CANCELED"]}},
        "Targets":[{"Id":"Notify","Arn":topic}]})
    output(t,"PipelineName",pipeline);output(t,"ClusterName",cluster);output(t,"ArtifactsBucket",bucket)
    output(t,"NotificationsTopic",topic)
    return t

if __name__=="__main__":
    destination=Path(__file__).resolve().parent
    for name, maker in (("network",network),("foundation",foundation),("platform",platform)):
        data=maker()
        # Compact serialization keeps templates below the 51,200-byte inline API limit.
        (destination/(name+".json")).write_text(json.dumps(data,separators=(",", ":"))+"\n")
        print(name, len(data['Resources']), 'resources')
