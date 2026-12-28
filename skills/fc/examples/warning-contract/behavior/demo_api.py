import warnings
def operation(state,category=RuntimeWarning,message='constant feature',reverse=False):
    state['phase']='started'
    events=[(message,category),('dropped observation',UserWarning)]
    for text,kind in (events[::-1] if reverse else events):warnings.warn(text,kind)
    state['phase']='completed'
    state['answer']=sum(state['input'])
    return state['answer']
def same_file_other_line(state):
    state['phase']='started'
    warnings.warn('constant feature',RuntimeWarning)
    warnings.warn('dropped observation',UserWarning)
    state['phase']='completed'
    state['answer']=sum(state['input'])
    return state['answer']
