"""Populate deployment parameters from AWS outputs and explicit operator inputs."""
import argparse
import json
import subprocess
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--project',default='python-api')
p.add_argument('--connection-arn',required=True)
p.add_argument('--repository',required=True,help='GitHub OWNER/REPO')
p.add_argument('--certificate-arn',required=True)
p.add_argument('--hosted-zone-id',required=True)
p.add_argument('--staging-domain',required=True)
p.add_argument('--production-domain',required=True)
p.add_argument('--alarm-email',required=True)
p.add_argument('--python-base',required=True)
a=p.parse_args()
raw=subprocess.check_output(['aws','cloudformation','describe-stacks','--stack-name',a.project+'-network','--output','json'],text=True)
outputs={o['OutputKey']:o['OutputValue'] for o in json.loads(raw)['Stacks'][0]['Outputs']}
bootstrap=json.loads(Path('config/bootstrap.json').read_text())
values={'Project':a.project,'VpcId':outputs['VpcId'],'PublicSubnets':outputs['PublicSubnets'],
        'PrivateSubnets':outputs['PrivateSubnets'],'VpcCidr':'10.42.0.0/16',
        'RepositoryName':a.project+'-images','InitialImage':bootstrap['IMAGE_URI'],
        'PythonBase':a.python_base,'ConnectionArn':a.connection_arn,'GitHubRepository':a.repository,
        'CertificateArn':a.certificate_arn,'HostedZoneId':a.hosted_zone_id,
        'StagingDomain':a.staging_domain,'ProductionDomain':a.production_domain,'AlarmEmail':a.alarm_email}
Path('config/parameters.json').write_text(json.dumps([{'ParameterKey':k,'ParameterValue':v} for k,v in values.items()],indent=2)+'\n')
print('Wrote config/parameters.json; review account, region, network and domains before creating a change set.')
