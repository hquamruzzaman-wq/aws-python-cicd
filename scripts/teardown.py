"""Preview or delete workload stacks. Never delete retained images, buckets or keys."""
import argparse
import json
import re
import subprocess
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--project',default='python-api')
p.add_argument('--execute',action='store_true')
a=p.parse_args()
if not re.fullmatch(r'[a-z][a-z0-9-]{2,20}',a.project):
    p.error('Invalid project name')
print('Delete platform, then network, then foundation. This interrupts both services.')
print('Retained ECR, S3 buckets and KMS keys remain and can continue to incur charges.')
if not a.execute:
    raise SystemExit(0)
Path('work').mkdir(exist_ok=True)
for suffix in ('platform','network','foundation'):
    stack=a.project+'-'+suffix
    inventory=subprocess.check_output(['aws','cloudformation','describe-stack-resources',
                                      '--stack-name',stack,'--output','json'],text=True)
    # Preserve physical resource IDs before the stack disappears.
    Path('work/'+stack+'-resources.json').write_text(json.dumps(json.loads(inventory),indent=2))
    subprocess.run(['aws','cloudformation','delete-stack','--stack-name',stack],check=True)
    subprocess.run(['aws','cloudformation','wait','stack-delete-complete','--stack-name',stack],check=True)
print('Stacks deleted. Review the saved inventories for retained resources; no retained data was purged.')
