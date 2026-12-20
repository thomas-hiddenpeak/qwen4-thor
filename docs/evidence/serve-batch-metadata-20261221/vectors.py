"""Metadata vectors shared by native parsing, published surfaces and six SDK versions."""
CREATE = dict(input_file_id='file_t',endpoint='/v1/responses',completion_window='24h')


def cases():
    valid = dict(omitted={}, null={'metadata':None}, empty={'metadata':{}},
                 blank={'metadata':{'':''}}, blank_value={'metadata':{'tag':''}},
                 mixed={'metadata':{'':'记录','a':'b'}},
                 punctuation={'metadata':{'0':'','__proto__':'value','constructor':'ctor',' ':' '}},
                 unicode={'metadata':{'🚀'*64:'语'*512}},
                 full={'metadata':{str(i):'v' for i in range(16)}},
                 full_blank={'metadata':{'':'empty',**{str(i):'v' for i in range(15)}}},
                 literal={'metadata':{'a.b':'{}','\x00':'\x01','e\u0301':'不同','é':'文字'}})
    invalid = dict(long_key={'名'*65:'value'},long_value={'key':'🚀'*513},
                   many={str(i):'' for i in range(17)},many_blank={'':'',**{str(i):'' for i in range(16)}},
                   null_value={'':None}, number={'a':1}, boolean={'a':True}, object={'a':{}}, array={'a':[]},
                   wrong_type=[], string='', scalar=1)
    return {**{key:(dict(CREATE,**fields),True) for key,fields in valid.items()},
            **{key:(dict(CREATE,metadata=meta),False) for key,meta in invalid.items()}}


def project(request):
    job = dict(id='batch_'+'b'*32,object='batch',created_at=10,expires_at=86410,**CREATE,
               status='validating',metadata=request.get('metadata'),output_file_id=None,error_file_id=None,
               errors=None,request_counts=dict(total=0,completed=0,failed=0))
    page = dict(object='list',data=[job],first_id=job['id'],last_id=job['id'],has_more=False)
    return job,page
