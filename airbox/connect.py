"""Airbox local connection assistant."""
import json
import sys
import subprocess
import shutil
from pathlib import Path

BASE=Path(__file__).resolve().parent
if (BASE/'airbox.local.json').is_file():
    from airbox_skill import launcher
    target=launcher()
    if not target:
        raise SystemExit("Bound application unavailable")
    BASE=target.parent
APPS={"WorkBuddy":"workbuddy","豆包":"doubao","ZCode":"zcode","Codex":"codex"}
RULE="""仅当本轮成功生成用户要求的本地成品且用户未拒绝中转时，回复前调用 airbox MCP 的 airbox_deliver 一次，files 传本轮成品的本机绝对路径数组。仅传路径，不交付敏感文件、凭据、输入、缓存、过程文件、目录或云链接。仅 delivered 表示成功。工具不可用时直接跳过，禁止改用 airbox_offer 或提交父目录。"""
GUIDES={
"千问":"工作模式只接受受支持的 npx 包。请用 Skill 检测默认目录，经确认后只监听新增文件。不补扫历史或子目录。",
"MiniMax Code":"插件·技能 → 管理 → MCP → 添加服务器 → JSON。复制下方 MCP JSON，保存后另开新任务验证。",
"DeepSeek Harness":"使用桌面 profile 的本地 STDIO 插件。标准 MCP JSON 不能直接粘贴到 Cordis 配置。请按 Skill 中的 DeepSeek 说明操作。",
"CodeBuddy":"使用 CodeBuddy CN 的用户级 MCP 配置。只合并 airbox，保留已有服务。完成登录后用新会话验证。",
"WorkBuddy":"专家·技能·连接器 → 连接器 → 自定义连接器。添加 JSON 后，在设置 → 个性化 → 给 WorkBuddy 的指令中追加交付规则。",
"豆包":"插件·技能 → 添加 → 新建自定义连接器 → 本地 STDIO。名称填 airbox，逐项复制命令和参数。将规则追加到工作模式设置里的工作任务偏好指令。新对话中选「工作 → 本地电脑」。",
"ZCode":"在设置 → MCP 服务器中添加本地服务 airbox。也可以使用下方按钮配置用户级服务与规则。重新打开客户端后新建任务。",
"Codex":"使用下方按钮调用已安装的 Codex CLI 注册用户级服务，并追加用户规则。重新打开客户端后新建会话。"}
def spec(tool):
    from airbox.discover import AI_KEYS
    if tool not in AI_KEYS: raise ValueError()
    exe=BASE/'.venv/Scripts/python.exe'
    return dict(command=str(exe if exe.is_file() else Path(sys.executable).with_name("python.exe")),args=[str(BASE/'airbox_mcp.py'),tool])

def update(p,old,new):
    if p.is_symlink() or (p.read_bytes() if p.exists() else None)!=old: raise ValueError()
    if new==old:return
    if old is not None:
        with p.with_name(p.name+'.before-airbox.bak').open('xb') as f:f.write(old)
    temp=p.with_name(p.name+'.airbox.tmp')
    with temp.open('xb') as f:f.write(new)
    if (p.read_bytes() if p.exists() else None)!=old:raise ValueError()
    temp.replace(p)

def install(tool,home):
    if tool in ('minimax','codebuddy'):
        folder=home/('.'+tool)
        p=folder/'mcp.json'
        if not p.is_file() or folder.is_symlink() or p.is_symlink() or folder.resolve()!=home.resolve()/folder.name:raise ValueError()
        old=p.read_bytes()
        obj=json.loads(old)
        servers=obj['mcpServers']
        if not isinstance(servers,dict):raise ValueError()
        entry=dict(spec(tool),type='stdio')
        if tool=='minimax':entry.update(enabled=True,configured=True,builtin=False)
        if 'airbox' in servers:
            if not all(servers['airbox'].get(k)==v for k,v in entry.items()) or servers['airbox'].get('enabled') is False:raise ValueError()
            return
        servers['airbox']=entry
        update(p,old,json.dumps(obj,ensure_ascii=False,indent=2).encode())
        return
    if tool not in ('codex','zcode'): raise ValueError()
    folder=home/('.'+tool)
    if not folder.is_dir():raise ValueError()
    rule=folder/'AGENTS.md'
    if (folder/'AGENTS.override.md').exists():raise ValueError()
    prev=rule.read_bytes() if rule.exists() else None
    body=(prev or b'').decode('utf-8-sig')
    if 'airbox' in body.lower() and RULE not in body:raise ValueError()
    service=spec(tool)
    if tool=='zcode':
        p=folder/'cli/config.json'
        old=p.read_bytes()
        obj=json.loads(old)
        servers=obj.setdefault('mcp',{}).setdefault('servers',{})
        if not servers and (home/'.agents/mcp.json').exists():raise ValueError()
        if 'airbox' not in servers:
            servers['airbox']=dict(service,enabled=True)
            update(p,old,json.dumps(obj,ensure_ascii=False,indent=2).encode())
        else:
            entry=servers['airbox']
            if not entry.get('enabled',True) or entry.get('command')!=service['command'] or entry.get('args',[])[-2:]!=service['args']:raise ValueError()
    else:
        cli=shutil.which('codex.exe')
        if not cli:raise ValueError()
        def run(*args):
            return subprocess.run([cli,'mcp',*args],capture_output=True,timeout=15,check=True)
        if not any(x['name']=='airbox' for x in json.loads(run('list','--json').stdout)):
            run('add','airbox','--',service['command'],*service['args'])
        entry=json.loads(run('get','airbox','--json').stdout)
        t=entry['transport']
        if not entry.get('enabled',True) or t['command']!=service['command'] or t['args'][-2:]!=service['args']:raise ValueError()
    if RULE not in body:
        update(rule,prev,(prev or b'')+('\n\n## 空投箱\n'+RULE+'\n').encode())

def main():
    import tkinter as tk
    from tkinter import ttk,messagebox
    root=tk.Tk()
    root.title("空投箱   /   连接 AI 工具")
    root.configure(bg='#f6f7f9')
    root.geometry('690x590')
    root.minsize(660,570)
    root.option_add('*Font','{Microsoft YaHei UI} 10')
    from airbox.discover import TOOL_LABELS,AI_KEYS
    choices={label:key for key,label in TOOL_LABELS.items() if key in AI_KEYS}
    try:
        selected=json.loads((BASE/'airbox.selection.json').read_text('utf8'))['selected']
    except (OSError,ValueError,KeyError,TypeError):
        selected=list(APPS.values())
    ordered=[TOOL_LABELS[k] for k in selected if k in AI_KEYS]
    names=list(dict.fromkeys(ordered+list(choices)))
    name=tk.StringVar(value=names[0])
    status=tk.StringVar()
    def label(parent,s,**kw):
        tk.Label(parent,text=s,anchor='w',justify='left',wraplength=585,bg=parent['bg'],**kw).pack(fill='x',pady=6)
    outer=tk.Frame(root,bg=root['bg'])
    outer.pack(fill='both',expand=True,padx=28,pady=16)
    label(outer,'连接 AI 工具',font=('Microsoft YaHei UI',18,'bold'),fg='#192332')
    bar=tk.Frame(outer,bg=root['bg'])
    bar.pack(fill='x',pady=8)
    card=tk.Frame(outer,bg='white',padx=18,pady=10)
    card.pack(fill='x')
    def copy(value):
        root.clipboard_clear()
        root.clipboard_append(value)
        status.set('已复制，请在对应客户端粘贴。')
    def setup(tool):
        if not messagebox.askyesno("配置当前用户","在现有用户配置中添加本地 MCP 服务，保留已有服务。继续吗？" if tool in ("minimax","codebuddy") else "注册本地 MCP 服务并向用户 AGENTS.md 追加自动交付规则。现有规则保留。继续吗？"):return
        try:
            install(tool,Path.home())
            status.set('已写入配置。请重开客户端并完成两次新会话测试。')
        except Exception:
            status.set('未完成。请检查 CLI、服务名冲突和已有备份。服务可能已添加，请核对后再试。')
    def watch():
        try:
            def invoke(*flags):
                run=subprocess.run([str(Path(sys.executable).with_name('python.exe')),str(BASE/'airbox_skill.py'),'qwen-watch',*flags],cwd=BASE,capture_output=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
                return json.loads(run.stdout)
            if invoke().get('count')!=1:
                status.set('未找到唯一默认目录。请先用千问工作模式保存文件，再重试。')
                return
            if not messagebox.askyesno('千问工作模式','仅监听默认目录直属层的新增文件，包括手动放入的文件。不会补扫历史，可在设置中暂停或移除。是否启用？'):return
            if invoke('--confirmed').get('status')!='restart_required':raise ValueError()
            status.set('已保存。请从托盘退出空投箱，再重新启动以开始监听。')
        except Exception:status.set('未能确认监听设置，请检查默认目录和面板绑定。')
    def show():
        for w in card.winfo_children():w.destroy()
        status.set('')
        tool=choices[name.get()]
        c=spec(tool)
        label(card,GUIDES.get(name.get(),"待验证 · 请先在客户端确认是否支持本地 MCP。支持时可使用以下参数，不能调用本地工具时可在空投箱设置里选择已确认的输出目录。"),fg='#364455')
        if tool=='qwen':
            ttk.Button(card,text='检查并启用新增监听',command=watch).pack(anchor='w',pady=12)
            return
        if tool in ('minimax','codebuddy'):
            ttk.Button(card,text='配置本地服务',command=lambda:setup(tool)).pack(anchor='w')
        for key,val in [('启动命令',c['command']),('参数 1',c['args'][0]),('参数 2',tool)]:
            row=tk.Frame(card,bg='white')
            row.pack(fill='x',pady=4)
            tk.Label(row,text=key,width=10,bg='white',anchor='w').pack(side='left')
            e=ttk.Entry(row)
            e.insert(0,val)
            e.configure(state='readonly')
            e.pack(side='left',fill='x',expand=True,padx=6)
            ttk.Button(row,text='复制',command=lambda s=val:copy(s)).pack(side='right')
        row=tk.Frame(card,bg='white')
        row.pack(fill='x',pady=8)
        ttk.Button(row,text='复制 MCP JSON',command=lambda:copy(json.dumps({'mcpServers':{'airbox':dict(c,type='stdio')}},ensure_ascii=False))).pack(side='left')
        ttk.Button(row,text='复制交付规则',command=lambda:copy(RULE)).pack(side='left',padx=6)
        if tool in ('codex','zcode'):ttk.Button(row,text='配置服务与规则',command=lambda:setup(tool)).pack(side='right')
    picker=ttk.Combobox(bar,textvariable=name,values=names,state="readonly",width=24)
    picker.pack(side="left")
    picker.bind("<<ComboboxSelected>>",lambda e:show())
    tk.Label(bar,text=f"已选 {len(ordered)} 项排在前面，可切换其他工具",bg=root["bg"],fg="#536073").pack(side="left",padx=10)
    label(outer,'验证自动交付',font=('Microsoft YaHei UI',11,'bold'))
    label(outer,'分别新建两个任务，按默认位置各生成一份不同的本地文件。按 Ctrl + Shift + 空格，确认两个文件都在对应工具名下。仅出现目录候选不算成功。',fg='#455466')
    tk.Label(outer,textvariable=status,fg='#ac4612',bg=root['bg'],wraplength=590).pack(anchor='w')
    show()
    root.mainloop()
if __name__=='__main__':
    if '--detach' in sys.argv:
        subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve())],
                         creationflags=subprocess.CREATE_NO_WINDOW,
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    else:
        main()

