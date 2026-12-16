"""Compile a fixed Game Boy cartridge into static C continuations.

Instructions, operands, relative branches and cycle costs are decoded here.
RAM execution is limited to explicitly mapped and byte-checked HRAM copies.
"""
from collections import deque

REG = ('g.b','g.c','g.d','g.e','g.h','g.l','get(hl())','g.a')
PAIR = ('bc()', 'de()', 'hl()', 'g.sp')
COND = ('!(g.f&Z)', 'g.f&Z', '!(g.f&C)', 'g.f&C')


def write(r, value):
    return f'put(hl(),{value});' if r == 6 else f'{REG[r]}={value};'


def pair(r, value):
    return f'g.sp={value};' if r == 3 else f'set_{PAIR[r][:2]}({value});'


def compile_cart(rom, profile):
    if len(rom)!=32768 or rom[0x148]!=0 or rom[0x143]==0xc0:
        raise ValueError('Expected a fixed 32 KiB DMG compatible cartridge with two fixed ROM banks')
    kind,ram=rom[0x147],rom[0x149]
    if not (kind in (0,1,25) and ram==0 or kind in (2,3,8,9,26,27) and ram in (1,2,3)):
        raise ValueError('Unsupported Game Boy mapper or RAM size')
    if (-sum(rom[0x134:0x14d])-25)&255 != rom[0x14d]:
        raise ValueError('Game Boy header checksum mismatch')
    if set(profile)-{'platform','interrupts','hram','targets','shared_bytes'}:
        raise ValueError('Unsupported cartridge profile fields')
    interrupts=profile.get('interrupts',[64])
    targets=profile.get('targets',[])
    copies=profile.get('hram',[])
    if not all(isinstance(x,list) for x in (interrupts,targets,copies)) or len(targets)>512 or len(copies)>127:
        raise ValueError('Expected bounded cartridge profile lists')
    if any(type(v)!=int or v not in range(64,97,8) for v in interrupts):
        raise ValueError('Invalid Game Boy interrupt vector')
    if any(type(v)!=int for v in targets):
        raise ValueError('Static targets must be integer addresses')
    # Some assemblers deliberately put a single instruction inside the
    # immediate of CP d8. Permit only the individually reviewed ROM bytes.
    shared=profile.get('shared_bytes',[])
    if not isinstance(shared,list) or len(shared)>64 or any(type(a)!=int or not 0<=a<32768 for a in shared):
        raise ValueError('Expected reviewed shared ROM byte addresses')
    mapped={}
    for item in copies:
        if not isinstance(item,list) or len(item)!=3 or any(type(v)!=int for v in item):
            raise ValueError('HRAM map needs [ROM offset, destination, length]')
        src,dst,size=item
        if not (0<=src<src+size<=32768 and 0xff80<=dst<dst+size<=0xffff):
            raise ValueError('Invalid HRAM copy bounds')
        for i in range(size):
            if dst+i in mapped: raise ValueError('Overlapping HRAM copies')
            mapped[dst+i]=src+i

    pending=deque([256]+interrupts+targets)
    owned=set()
    blocks={}
    def byte(addr):
        if 0<=addr<32768 and not 0x104<=addr<0x150:
            return rom[addr]
        if addr in mapped:
            return rom[mapped[addr]]
        raise ValueError(f'Unmapped Game Boy code address {addr:#06x}')

    while pending:
        pc=pending.popleft()
        if pc in blocks: continue
        op=byte(pc)
        x,y,z=op>>6,(op>>3)&7,op&7
        p,q=y>>1,y&1
        size=1
        def imm():
            nonlocal size
            size+=1
            return byte(pc+size-1)
        def word():
            return imm()+256*imm()
        def jump(target):
            pending.append(target)
            return f'g.pc={target};'
        def signed(v):
            return v-256 if v>=128 else v
        body=None
        cycles=4
        fall=True
        if x==0:
            if z==0:
                if y==0: body=''
                elif y==1:
                    address=word()
                    body=f'put({address},g.sp);put({(address+1)&65535},g.sp>>8);'
                    cycles=20
                elif y==2 and imm()==0:
                    body='g.stopped=1;g.divider=0;'
                elif y>=3:
                    branch=jump(pc+2+signed(imm()))
                    if y==3: body,cycles,fall=branch,12,False
                    else: body,cycles=f'if({COND[y-4]}){{{branch}cost+=4;}}',8
            elif z==1:
                if q: body,cycles=f'addhl({PAIR[p]});',8
                else: body,cycles=pair(p,word()),12
            elif z==2:
                addr=PAIR[min(p,2)]
                body=f'g.a=get({addr});' if q else f'put({addr},g.a);'
                if p>=2: body+=pair(2,'hl()+1' if p==2 else 'hl()-1')
                cycles=8
            elif z==3:
                body,cycles=pair(p,PAIR[p]+('-1' if q else '+1')),8
            elif z in (4,5):
                body=write(y,f'inc8({REG[y]},{z-4})')
                cycles=12 if y==6 else 4
            elif z==6:
                body,cycles=write(y,imm()),12 if y==6 else 8
            elif z==7:
                body=(f'g.a=rotate(g.a,{y});g.f&=C;' if y<4 else
                      ('daa();','g.a=~g.a;g.f|=N|H;','g.f=(g.f&Z)|C;','g.f=(g.f&Z)|((g.f^C)&C);')[y-4])
        elif x==1:
            if op==0x76: body='g.halted=1;'
            else: body,cycles=write(y,REG[z]),8 if 6 in (y,z) else 4
        elif x==2:
            body,cycles=f'alu{y}({REG[z]});',8 if z==6 else 4
        elif z==0:
            if y<4: body,cycles=f'if({COND[y]}){{g.pc=pop();cost+=12;}}',8
            elif y in (4,6):
                addr=0xff00+imm()
                body,cycles=(f'put({addr},g.a);' if y==4 else f'g.a=get({addr});'),12
            else:
                value=f'spadd({imm()})'
                body,cycles=pair(3 if y==5 else 2,value),16 if y==5 else 12
        elif z==1:
            if not q: body,cycles=(pair(p,'pop()') if p!=3 else 'set_af(pop());'),12
            elif p<=1:
                body,cycles,fall='g.pc=pop();'+('g.ime=1;g.ei=0;' if p else ''),16,False
            elif p==2: body,fall='g.pc=hl();',False
            else: body,cycles='g.sp=hl();',8
        elif z==2 and y>=4:
            addr='0xff00+g.c' if y%2==0 else word()
            body,cycles=(f'put({addr},g.a);' if y<6 else f'g.a=get({addr});'),8 if y%2==0 else 16
        elif (z in (2,4) and y<4) or op in (0xc3,0xcd) or z==7:
            call=z in (4,7) or op==0xcd
            branch=jump(y*8 if z==7 else word())
            if call: branch=f'push({pc+size});'+branch
            if z in (2,4):
                body,cycles=f'if({COND[y]}){{{branch}cost+={12 if call else 4};}}',12
            else: body,cycles,fall=branch,24 if op==0xcd else 16,call
        elif op==0xcb:
            cb=imm()
            group,kind,r=cb>>6,(cb>>3)&7,cb&7
            if group==0: body=write(r,f'rotate({REG[r]},{kind})')
            elif group==1: body=f'g.f=(g.f&C)|H|(({REG[r]}&{1<<kind})?0:Z);'
            else: body=write(r,f'{REG[r]}'+('&~' if group==2 else '|')+str(1<<kind))
            cycles=(12 if group==1 else 16) if r==6 else 8
        elif op==0xf3: body='g.ime=g.ei=0;'
        elif op==0xfb: body='if(!g.ei)g.ei=2;'
        elif z==5 and not q:
            value=PAIR[p] if p!=3 else 'g.a*256+g.f'
            body,cycles=f'push({value});',16
        elif z==6: body,cycles=f'alu{y}({imm()});',8
        if body is None: raise ValueError(f'Unsupported SM83 instruction {op:#04x} at {pc:#06x}')
        guard=''
        for address in range(pc,pc+size):
            if address in owned and address not in shared: raise ValueError(f'Overlapping SM83 instruction at {address:#06x}')
            owned.add(address)
            if address in mapped:
                guard+=f'if(get({address})!={byte(address)})return fail(s,"Changed HRAM code");'
        # Some copied DMA routines end in RET Z after DEC A / JR NZ.
        # Never decode unmapped HRAM. Reject an unexpected fallthrough.
        if pc in mapped and pc+size not in mapped and op in (0xc0,0xc8,0xd0,0xd8):
            body+='else return fail(s,"Unmapped HRAM fallthrough");'
            fall=False
        advance=jump(pc+size) if fall else ''
        blocks[pc]=f'case {pc}: {guard}cost={cycles};{advance}{body}break;'
    # Split at page boundaries to keep the C optimizer and Wasm nesting
    # bounded even on cartridges with thousands of reachable instructions.
    pages={}
    for address in sorted(blocks):
        pages.setdefault(address>>8,[]).append(blocks[address])
    functions=[]
    dispatch=[]
    for index,lines in pages.items():
        functions.extend([f'static int page_{index}(Cpu*s){{unsigned cost;switch(g.pc){{',
                          *lines,'default:return fail(s,"Uncompiled SM83 continuation");}',
                          'if(g.ei&&!--g.ei)g.ime=1;tick(cost);return !s->failed;}'])
        dispatch.append(f'case {index}:if(!page_{index}(s))return 0;break;')
    code='\n'.join(functions)+'\n#define PAGE_DISPATCH '+' '.join(dispatch)
    return code,dict(architecture='sm83',instructions=len(blocks),name='sm83',entry=256,
                     interrupts=interrupts,targets=targets,hram=copies,shared_bytes=shared,cpu_interpreter=False)


def local_recipe(source, profile=None):
    """Use an explicit profile or a checksum-bound set of additional roots.

    Unknown revisions use the same compiler, with entry and VBlank roots.
    There is no title lookup, binary patch or network dependency.
    """
    import hashlib
    import json
    from pathlib import Path
    with Path(source).open('rb') as stream:
        data=stream.read(32769)
    if len(data)!=32768:
        raise ValueError('Expected a 32 KiB cartridge')
    digest=hashlib.sha256(data).hexdigest()
    if profile is None:
        path=Path(__file__).parent/'templates'/'portable'/'gb_profiles.json'
        profiles=json.loads(path.read_text(encoding='utf-8'))
        profile=next((entry['profile'] for entry in profiles.values()
                      if entry['sha256']==digest),{'platform':'gb'})
    if not isinstance(profile,dict) or profile.get('platform')!='gb':
        raise ValueError('Expected a Game Boy cartridge profile')
    return {'sha256':digest,'profile':profile}
