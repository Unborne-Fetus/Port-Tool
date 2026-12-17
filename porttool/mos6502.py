"""Recover NMOS 6502 instructions into static C continuations.

Only file-backed code is decoded. Indirect jumps need reviewed destinations.
The generated player never fetches or decodes instructions at runtime.
"""
from collections import deque


def compile_6502(read_byte, roots, targets=None, shared_bytes=()):
    if targets is None:targets=[]
    if not isinstance(roots, list) or not roots or len(roots)>32:
        raise ValueError('Expected 1 to 32 reviewed 6502 roots')
    if not isinstance(targets,list) or len(targets)>512:
        raise ValueError('Expected a bounded list of indirect 6502 destinations')
    if any(type(a)!=int or not 0<=a<=65535 for a in roots+targets):
        raise ValueError('Invalid 6502 code address')
    if not isinstance(shared_bytes,(list,tuple)) or len(shared_bytes)>64 or any(type(a)!=int or not 0<=a<=65535 for a in shared_bytes):
        raise ValueError('Expected bounded reviewed overlapping 6502 bytes')
    for a in shared_bytes:read_byte(a)
    pending=deque(roots+targets)
    blocks,owned={},{}
    # Mnemonic, addressing mode and base cycles for documented opcodes only.
    table={}
    def row(name, values):
        for opcode,mode,cycles in values:
            table[opcode]=(name,mode,cycles)
    modes=['ix','zp','imm','abs','iy','zpx','aby','abx']
    for name,start in [('ora',0),('and',32),('eor',64),('adc',96),('lda',160),('cmp',192),('sbc',224)]:
        row(name,[(start+op,m,c) for op,m,c in zip([1,5,9,13,17,21,25,29],modes,[6,3,2,4,5,4,4,4])])
    row('sta',[(0x81,'ix',6),(0x85,'zp',3),(0x8d,'abs',4),(0x91,'iy',6),(0x95,'zpx',4),(0x99,'aby',5),(0x9d,'abx',5)])
    row('ldx',[(0xa2,'imm',2),(0xa6,'zp',3),(0xae,'abs',4),(0xb6,'zpy',4),(0xbe,'aby',4)])
    row('ldy',[(0xa0,'imm',2),(0xa4,'zp',3),(0xac,'abs',4),(0xb4,'zpx',4),(0xbc,'abx',4)])
    row('stx',[(0x86,'zp',3),(0x96,'zpy',4),(0x8e,'abs',4)])
    row('sty',[(0x84,'zp',3),(0x94,'zpx',4),(0x8c,'abs',4)])
    for name,start in [('asl',0),('rol',32),('lsr',64),('ror',96)]:
        row(name,[(start+6,'zp',5),(start+10,'acc',2),(start+14,'abs',6),(start+22,'zpx',6),(start+30,'abx',7)])
    for name,start in [('dec',192),('inc',224)]:
        row(name,[(start+6,'zp',5),(start+14,'abs',6),(start+22,'zpx',6),(start+30,'abx',7)])
    for name,start in [('cpx',224),('cpy',192)]:
        row(name,[(start,'imm',2),(start+4,'zp',3),(start+12,'abs',4)])
    row('bit',[(0x24,'zp',3),(0x2c,'abs',4)])
    # Stable combined operations used by 6507 homebrew. Electrical/unstable
    # opcodes and JAM remain rejected rather than approximated.
    combined={'slo':('asl','ora'),'rla':('rol','and'),'sre':('lsr','eor'),
              'rra':('ror','adc'),'dcp':('dec','cmp'),'isc':('inc','sbc')}
    for name,start in [('slo',0),('rla',32),('sre',64),('rra',96),('dcp',192),('isc',224)]:
        row(name,[(start+op,m,c) for op,m,c in zip([3,7,15,19,23,27,31],['ix','zp','abs','iy','zpx','aby','abx'],[8,5,6,8,6,7,7])])
    row('lax',[(0xa3,'ix',6),(0xa7,'zp',3),(0xaf,'abs',4),(0xb3,'iy',5),(0xb7,'zpy',4),(0xbf,'aby',4)])
    row('sax',[(0x83,'ix',6),(0x87,'zp',3),(0x8f,'abs',4),(0x97,'zpy',4)])
    row('anc',[(0x0b,'imm',2),(0x2b,'imm',2)])
    row('alr',[(0x4b,'imm',2)])
    row('axs',[(0xcb,'imm',2)])
    row('sbc',[(0xeb,'imm',2)])
    row('nop',[(op,'imm',2) for op in (0x80,0x82,0x89,0xc2,0xe2)]
        +[(op,'zp',3) for op in (0x04,0x44,0x64)]
        +[(op,'zpx',4) for op in (0x14,0x34,0x54,0x74,0xd4,0xf4)]
        +[(0x0c,'abs',4)]+[(op,'abx',4) for op in (0x1c,0x3c,0x5c,0x7c,0xdc,0xfc)])
    simple={0x18:'g.p&=~1;',0x38:'g.p|=1;',0x58:'g.p&=~4;',0x78:'g.p|=4;',
            0xb8:'g.p&=~64;',0xd8:'g.p&=~8;',0xf8:'g.p|=8;',0xea:'',
            0x88:'g.y=mos_nz(g.y-1);',0xc8:'g.y=mos_nz(g.y+1);',0xca:'g.x=mos_nz(g.x-1);',0xe8:'g.x=mos_nz(g.x+1);',
            0x8a:'g.a=mos_nz(g.x);',0x98:'g.a=mos_nz(g.y);',0xaa:'g.x=mos_nz(g.a);',0xa8:'g.y=mos_nz(g.a);',
            0xba:'g.x=mos_nz(g.sp);',0x9a:'g.sp=g.x;'}
    simple.update({op:'' for op in (0x1a,0x3a,0x5a,0x7a,0xda,0xfa)})
    branches={0x10:'!(g.p&128)',0x30:'g.p&128',0x50:'!(g.p&64)',0x70:'g.p&64',
              0x90:'!(g.p&1)',0xb0:'g.p&1',0xd0:'!(g.p&2)',0xf0:'g.p&2'}
    def edge(address):
        address&=65535
        read_byte(address)
        pending.append(address)
        return address
    while pending:
        pc=pending.popleft()
        if pc in blocks: continue
        if len(blocks)>=20000: raise ValueError('6502 static instruction budget exceeded')
        op=read_byte(pc)
        size,cycles,body,terminal=1,2,'',False
        def operand(count=1):
            return sum(read_byte((pc+1+i)&65535)<<(8*i) for i in range(count))
        if op in simple: body=simple[op]
        elif op in branches:
            size=2; displacement=operand();target=edge(pc+2+(displacement if displacement<128 else displacement-256))
            body=f'if({branches[op]}){{cost+=1+({(pc+2)&0xff00}u!=({target}u&0xff00));g.pc={target};}}'
        elif op in (0x4c,0x6c,0x20):
            size=3;target=operand(2)
            if op==0x6c:
                if not targets: raise ValueError(f'Indirect 6502 JMP at {pc:#x} requires reviewed targets')
                # NMOS JMP wraps the high-byte fetch within its pointer page.
                hi=(target&0xff00)|((target+1)&255)
                body=f'g.pc=read8({target})+256u*read8({hi});switch(g.pc){{'+''.join(f'case {t}:break;' for t in targets)+'default:return fail(s,"Unreviewed indirect 6502 jump");}'
                cycles=5
            else:
                target=edge(target)
                if op==0x20:
                    edge(pc+3)
                    body=f'push8({(pc+2)>>8});push8({(pc+2)&255});';cycles=6
                else: cycles=3
                body+=f'g.pc={target};'
            terminal=True
        elif op==0x60:
            body='address=pop8();g.pc=(address+256u*pop8()+1)&65535;';cycles=6;terminal=True
        elif op==0x40:
            body='g.p=(pop8()|32)&239;address=pop8();g.pc=address+256u*pop8();';cycles=6;terminal=True
        elif op==0x48:body='push8(g.a);';cycles=3
        elif op==0x08:body='push8(g.p|48);';cycles=3
        elif op==0x68:body='g.a=mos_nz(pop8());';cycles=4
        elif op==0x28:body='g.p=(pop8()|32)&239;';cycles=4
        elif op in table:
            name,mode,cycles=table[op]
            size=3 if mode in ('abs','abx','aby') else 1 if mode=='acc' else 2
            base=operand(size-1) if size>1 else 0
            addresses={'zp':str(base),'zpx':f'({base}+g.x)&255','zpy':f'({base}+g.y)&255',
                       'abs':str(base),'abx':f'({base}+g.x)&65535','aby':f'({base}+g.y)&65535',
                       'ix':f'read8(({base}+g.x)&255)+256u*read8(({base}+g.x+1)&255)',
                       'iy':f'(read8({base})+256u*read8({(base+1)&255})+g.y)&65535'}
            if mode=='imm':body=f'v={base};'
            elif mode=='acc':body='v=g.a;'
            else:
                body=f'address={addresses[mode]};'
                if not name.startswith('st') and name!='sax':body+='v=read8(address);'
                if name not in ('sta','stx','sty','sax','asl','lsr','rol','ror','inc','dec',*combined):
                    if mode in ('abx','aby'):body+=f'cost+=(({base}&0xff00)!=(address&0xff00));'
                    elif mode=='iy':body+='cost+=((address-g.y)&0xff00)!=(address&0xff00);'
            if name=='nop':pass
            elif name=='lax':body+='g.a=g.x=mos_nz(v);'
            elif name=='sax':body+='write8(address,g.a&g.x);'
            elif name=='anc':body+='g.a=mos_nz(g.a&v);g.p=(g.p&254)|(g.a>>7);'
            elif name=='alr':body+='g.a=shift8(g.a&v,1);'
            elif name=='axs':body+='address=g.a&g.x;compare8(address,v);g.x=address-v;'
            elif name in combined:
                modify,alu=combined[name]
                body+='write8(address,v);'
                body+=f'v=mos_nz(v{"+" if modify=="inc" else "-"}1);' if modify in ('inc','dec') else f'v=shift8(v,{["asl","lsr","rol","ror"].index(modify)});'
                body+='write8(address,v);'
                if alu in ('ora','and','eor'):body+='g.a=mos_nz(g.a'+{'ora':'|','and':'&','eor':'^'}[alu]+'v);'
                elif alu=='cmp':body+='compare8(g.a,v);'
                else:body+=f'adc8(v,{int(alu=="sbc")});'
            elif name.startswith('ld'):body+=f'g.{name[-1]}=mos_nz(v);'
            elif name.startswith('st'):body+=f'write8(address,g.{name[-1]});'
            elif name in ('ora','and','eor'):body+='g.a=mos_nz(g.a'+{'ora':'|','and':'&','eor':'^'}[name]+'v);'
            elif name in ('adc','sbc'):body+=f'adc8(v,{int(name=="sbc")});'
            elif name in ('cmp','cpx','cpy'):body+=f'compare8(g.{"a" if name=="cmp" else name[-1]},v);'
            elif name=='bit':body+='g.p=(g.p&61)|(v&192)|((g.a&v)?0:2);'
            else:
                # Read/modify/write instructions drive the original byte first.
                if mode!='acc':body+='write8(address,v);'
                if name in ('inc','dec'):body+=f'v=mos_nz(v{"+" if name=="inc" else "-"}1);'
                else:body+=f'v=shift8(v,{["asl","lsr","rol","ror"].index(name)});'
                body+='g.a=v;' if mode=='acc' else 'write8(address,v);'
        else:
            raise ValueError(f'Unsupported 6502 opcode {op:#04x} at {pc:#06x}')
        for a in range(pc,pc+size):
            a&=65535
            if a in owned and owned[a]!=pc and a not in shared_bytes: raise ValueError(f'Overlapping 6502 instruction at {a:#06x}')
            owned[a]=pc
        advance=f'g.pc={edge(pc+size)};' if not terminal else ''
        blocks[pc]=f'case {pc}:cost={cycles};{advance}{body}break;'
    pages={}
    for pc in sorted(blocks):pages.setdefault(pc>>8,[]).append(blocks[pc])
    code=[]
    for page,lines in pages.items():
        code.extend([f'static int mos_page_{page}(Cpu*s){{unsigned cost,address=0;uint8_t v=0;switch(g.pc){{',
                     *lines,'default:return fail(s,"Uncompiled 6502 destination");}',
                     'tick(cost);return !s->failed;}'])
    code.extend(['static int mos_step(Cpu*s){switch(g.pc>>8){',
                 *(f'case {page}:return mos_page_{page}(s);' for page in pages),
                 'default:return fail(s,"Uncompiled 6502 destination");}}'])
    return '\n'.join(code),dict(architecture='mos6502',instructions=len(blocks),roots=roots,targets=targets,shared_bytes=list(shared_bytes),cpu_interpreter=False)
