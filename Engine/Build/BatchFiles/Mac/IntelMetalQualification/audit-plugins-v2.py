import os,json,sys,pathlib,re,struct,collections
e,t=map(pathlib.Path,sys.argv[1:]); rows=[]
logs='\n'.join((t/n).read_text(errors='replace') for n in ('qualification.log','metahuman-qualification.log','full-editor-v6-mh.log','mh-visual-gate-v7_2.log','intel-visual-gate.log') if (t/n).exists())
loaded=set(re.findall(r"InternalLoadLibrary: '([^']+)'",logs))
def parse(p):
    s=p.read_text(encoding='utf-8-sig')
    # Remove trailing commas accepted by Unreal's descriptor reader, outside strings.
    s=re.sub(r'("(?:\\.|[^"\\])*")|,\s*(?=[}\]])',lambda m:m.group(1) or '',s)
    return json.loads(s)
def arches(p):
    if not p or not p.is_file():return []
    with p.open('rb') as f: h=f.read(4096)
    if len(h)<8:return []
    magic=h[:4]
    if magic in (b'\xca\xfe\xba\xbe',b'\xca\xfe\xba\xbf'):
        n=struct.unpack_from('>I',h,4)[0]; step=32 if magic[-1]==0xbf else 20
        return [struct.unpack_from('>I',h,8+i*step)[0] for i in range(min(n,(len(h)-8)//step))]
    if magic in (b'\xcf\xfa\xed\xfe',b'\xce\xfa\xed\xfe'):
        return [struct.unpack_from('<I',h,4)[0]]
    return []
def allowed(d):
    a=d.get('PlatformAllowList',d.get('WhitelistPlatforms',[])); b=d.get('PlatformDenyList',d.get('BlacklistPlatforms',[]))
    return ((not a and not d.get('HasExplicitPlatforms',False)) or 'Mac' in a) and 'Mac' not in b
for base in [e/'Plugins',e/'Platforms']:
 if not base.exists():continue
 for root,dirs,files in os.walk(base):
    dirs[:]=[d for d in dirs if d not in ('Content','Intermediate','Source','Binaries','Resources','Shaders','ThirdParty','Saved')]
    for f in files:
      if not f.endswith('.uplugin'):continue
      p=pathlib.Path(root)/f
      try:d=parse(p)
      except Exception as ex:print('PARSE_ERROR',p,ex);continue
      bp=p.parent/'Binaries/Mac'; mapping={}
      if bp.exists():
        for mf in bp.rglob('UnrealEditor.modules'):
          try:
            for n,v in parse(mf).get('Modules',{}).items():mapping[n]=mf.parent/v
          except Exception:pass
      mods=[]
      for m in d.get('Modules',[]):
        n=m['Name']; binary=mapping.get(n,bp/('libUnrealEditor-'+n+'.dylib')); arch=arches(binary)
        mods.append(dict(name=n,type=m.get('Type'),mac_allowed=allowed(m),explicit_platforms=m.get('HasExplicitPlatforms',False),program_allow_list=m.get('ProgramAllowList',[]),binary=str(binary) if binary.exists() else None,x64=0x1000007 in arch,arm64=0x100000c in arch,loaded=n in loaded))
      rows.append(dict(name=p.stem,path=str(p.relative_to(e)),enabled=d.get('EnabledByDefault'),platforms=d.get('SupportedTargetPlatforms'),mac_allowed=((not d.get('SupportedTargetPlatforms') and not d.get('HasExplicitPlatforms',False)) or 'Mac' in d.get('SupportedTargetPlatforms',[])),dependencies=[x['Name'] for x in d.get('Plugins',[]) if x.get('Enabled') and allowed(x)],modules=mods))
(t/'plugin-audit-v2.json').write_text(json.dumps(rows,indent=2))
mac=[m for r in rows if r['mac_allowed'] for m in r['modules'] if m['mac_allowed'] and m['type'] != 'Program' and not m['program_allow_list']]
print('DESCRIPTORS',len(rows),'MODULES',sum(len(r['modules']) for r in rows),'MAC_DECLARED',len(mac),'X64',sum(m['x64'] for m in mac),'LOADED',sum(m['loaded'] for m in mac))
print('MetaHuman/MCP:')
for r in rows:
 if any(k in r['name'].lower() for k in ('metahuman','modelcontext','assistant','mcpclient')):
    print(r['name'], 'mac',r['mac_allowed'],'x64',sum(m['x64'] for m in r['modules']),'loaded',sum(m['loaded'] for m in r['modules']),'total',len(r['modules']))
print("Editor/runtime missing x64 after explicit-platform/program filtering:")
for r in rows:
    for m in r["modules"]:
        if m in mac and not m["x64"]:print(r["name"],m["name"],m["type"],m["binary"])
print("Note: binary presence and loaded status are not functional qualification; platform extensions and target rules can further refine eligibility.")
