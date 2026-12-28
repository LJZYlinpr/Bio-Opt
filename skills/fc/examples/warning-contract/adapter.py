from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from behavior.gate import CASES as ids,checked_run
CASES={k:dict(label='Behavior check '+k,features=['checked_run'],candidate='Behavior only. Ignore timing.') for k in ids}
def run(case,variant,seed):
    return checked_run(case,variant,seed)
