import warnings
import demo_api
def same(state):
    return demo_api.operation(state)
def moved(state):
    state['phase']='started'
    warnings.warn('constant feature',RuntimeWarning)
    warnings.warn('dropped observation',UserWarning)
    state['phase']='completed'
    state['answer']=sum(state['input'])
    return state['answer']
def partial(state):
    try:return demo_api.operation(state)
    except RuntimeWarning:
        state['phase']='changed'
        raise
def changed_args(state):
    try:return demo_api.operation(state)
    except RuntimeWarning:raise RuntimeWarning('constant feature',1)
def line(state):return demo_api.same_file_other_line(state)
def message(state):return demo_api.operation(state,message='constant column')
def category(state):return demo_api.operation(state,category=FutureWarning)
def reverse(state):return demo_api.operation(state,reverse=True)
def exc_type(state):
    try:return demo_api.operation(state)
    except RuntimeWarning as e:raise UserWarning(*e.args)
