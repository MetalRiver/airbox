"""Local stdio adapter. Submit explicitly selected outputs without proposing a folder."""
import json
import sys
from pathlib import Path
from airbox_skill import deliver

def handle(method, params, app):
    if method == 'initialize':
        info = dict(protocolVersion=params.get('protocolVersion','2024-11-05'),
                    capabilities={'tools':{}}, serverInfo={'name':'airbox','version':'1.1.0'})
        if app == 'deepseek':
            info['instructions'] = ('空投箱是已连接的本地成品交付服务。用户要求创建文件且没有拒绝中转时，'
                '在本轮保存完成后、回复前调用 airbox_deliver 一次。files 只传本轮新建的最终交付文件的绝对路径。'
                '排除敏感内容、凭据、已有文件、目录、中间文件、缓存及链接。若不可用则跳过，仅 delivered 代表成功。')
        return info
    if method == 'ping':
        return {}
    if method == 'tools/list':
        return { 'tools':[dict(name='airbox_deliver',description='交付本轮新生成的本地成品文件到空投箱首页。只传成品的绝对路径数组，不传内容、目录或素材。',inputSchema={
            'type':'object','properties':{'files':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':32}},
            'required':['files'],'additionalProperties':False})]}
    if method == 'tools/call' and params.get('name') == 'airbox_deliver':
        paths = params.get('arguments',{}).get('files')
        status = deliver(app,paths)['status'] if isinstance(paths,list) else 'rejected'
        return {'content':[{'type':'text','text':status}], 'isError':status!='delivered'}
    return None

def main():
    app=sys.argv[1] if len(sys.argv)==2 else ''
    from airbox.discover import AI_KEYS
    if app not in AI_KEYS:
        return 2
    for line in sys.stdin.buffer:
        msg={}
        try:
            msg=json.loads(line)
            if not isinstance(msg,dict) or 'id' not in msg:
                continue
            result=handle(msg.get('method'),msg.get('params',{}),app)
            response={'result':result} if result is not None else {'error':{'code':-32601,'message':'Method not found'}}
        except Exception:
            response={'error':{'code':-32603,'message':'Airbox operation failed'}}
        print(json.dumps(dict(jsonrpc='2.0',id=msg.get('id'),**response)),flush=True)
if __name__=='__main__':
    sys.exit(main())
