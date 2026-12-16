"""Lost reply and independent writer cases shared by preflight and Thor."""
def cases(label, chat, conv):
    role = (
        {'python-2.8.1': ('chat','create'),
           'python-2.33.0': ('conversation','append'),
           'python-3.42.1': ('chat','append'),
           'python-3.55.1': ('conversation',),
           'node-6.34.0': ('chat','append'),
           'node-7.47.0': ('conversation','create')})[label]
    return [dict(name=name, key='write-'+label+'-'+name, id=chat if name=='chat' else conv,
                 **(dict(items=[dict(role='user',content=label+' one record')])
                    if name=='append' else dict(metadata=dict(writer=label))))
            for name in role]
