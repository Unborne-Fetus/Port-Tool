"""Strict static lowering of reviewed homebrew callbacks, never an opcode runner.

This is an additional small-program backend. Existing console compilers remain
unchanged. Unsupported instructions, indirect calls, and malformed edges reject
the entire translation before a build directory is created.
"""
from collections import deque


def signed(n, bits):
    return (n ^ (1 << (bits - 1))) - (1 << (bits - 1))


class Translator:
    def __init__(self, data, base, arch, roots, *, services=None):
        if not isinstance(data, bytes) or not 2 <= len(data) <= 2 * 1024 * 1024:
            raise ValueError("Callback text must contain 2 bytes to 2 MiB")
        if arch not in ("arm", "mips", "sh2", "sh4", "m68k", "huc6280"):
            raise ValueError("Unsupported static callback architecture")
        self.data, self.base, self.arch = data, base, arch
        self.roots = roots
        self.services = services or {}
        self.blocks, self.owned, self.slots = {}, {}, set()
        self.pending = deque(roots)

    def read(self, addr, n, endian=None):
        off = addr - self.base
        if off < 0 or off + n > len(self.data):
            raise ValueError(f"Static callback edge leaves file-backed text at {addr:#x}")
        return int.from_bytes(self.data[off:off+n], endian or ("big" if self.arch in ("sh2", "m68k") else "little"))

    def edge(self, target):
        alignment = 4 if self.arch in ("arm", "mips") else 1 if self.arch == "huc6280" else 2
        if target % alignment:
            raise ValueError(f"Misaligned static callback target {target:#x}")
        self.read(target, alignment)
        self.pending.append(target)
        return f"if(s->yielded){{s->yielded=0;s->pc={target}u;return !s->failed;}}goto p{target:x};"

    def own(self, addr, size):
        for a in range(addr, addr+size):
            if a in self.owned and self.owned[a] != addr:
                raise ValueError(f"Overlapping instruction or operand target at {addr:#x}")
            self.owned[a] = addr

    def delay(self, addr, *, load=False):
        # Inline the slot, never make it a dispatch target. A PS1 load still
        # requires an explicit NOP until pending register writes are modeled.
        mips = self.arch == 'mips'
        width = 4 if mips else 2
        word = self.read(addr, width)
        if addr in self.blocks or addr in self.slots:
            raise ValueError(f"Shared delay slot at {addr:#x}")
        self.slots.add(addr)
        self.own(addr, width)
        if load and word:
            raise ValueError(f"Expected NOP after MIPS load at {addr:#x}")
        body, _ = (self.mips if mips else self.sh)(addr, slot=True)
        return ('if(!budget--)return fail(s,"Delay slot budget exhausted");'
                + body + 'if(s->failed)return 0;')

    def arm(self, pc):
        w = self.read(pc, 4)
        cond, rn, rd, rm = w >> 28, (w >> 16)&15, (w >> 12)&15, w&15
        nxt = pc+4
        conditions = ["s->z", "!s->z", "s->c", "!s->c", "s->n", "!s->n", "s->v", "!s->v",
                      "s->c&&!s->z", "!s->c||s->z", "s->n==s->v", "s->n!=s->v",
                      "!s->z&&s->n==s->v", "s->z||s->n!=s->v", "1"]
        if cond == 15:
            raise ValueError("ARM unconditional extension is unsupported")
        body = ""
        if w & 0x0e000000 == 0x0a000000:
            target = pc+8+4*signed(w&0xffffff, 24)
            if w & 0x1000000:
                self.edge(nxt)  # A verified return may resume only compiled code.
                body = f"r[14]={nxt}u;" + (f"service(s,{self.services[target]});" if target in self.services else self.edge(target))
            else:
                body = self.edge(target)
            if cond == 14 and not (w & 0x1000000 and target in self.services):
                return body, 4
        elif w & 0x0ffffff0 == 0x012fff10:
            if rm != 14:
                raise ValueError("Only ARM BX LR returns are supported")
            body = "if(r[14]==0xffffffffu)return !s->failed;pc=r[14];goto dispatch;"
            if cond == 14:
                return body, 4
        elif w & 0x0f000000 == 0x0f000000:
            if w & 0xffffff not in (4, 5, 0x040000, 0x050000):
                raise ValueError("Unsupported ARM BIOS service")
            body = f"s->pc={nxt}u;return !s->failed;"
            if cond == 14:
                self.edge(nxt)
                return body, 4
        elif w & 0x0c000000 == 0x04000000 and not w & 0x02000000:
            if rd == 15 or rn == 15 and not w & 0x100000:
                raise ValueError("ARM memory writes to PC/text are unsupported")
            width = 1 if w & 0x400000 else 4
            base = f"{pc+8}u" if rn == 15 else f"r[{rn}]"
            delta = (w&4095)*(1 if w & 0x800000 else -1)
            address = f"({base}+({delta}u))" if w & 0x1000000 else base
            body = f"r[{rd}]=rd(s,{address},{width});" if w & 0x100000 else f"wr(s,{address},{width},r[{rd}]);"
            if w & 0x200000 or not w & 0x1000000:
                if rn == 15 or rn == rd and w & 0x100000:
                    raise ValueError("Unpredictable ARM writeback")
                body += f"r[{rn}]+={delta}u;"
        elif w & 0x0e000090 == 0x00000090 and w & 0x60:
            if rn == 15 or rd == 15 or not w & 0x1000000 or w & 0x200000:
                raise ValueError("Unsupported ARM halfword addressing")
            delta = ((w>>4)&0xf0)|(w&15) if w & 0x400000 else None
            if delta is None:
                raise ValueError("ARM halfword register offsets are unsupported")
            address = f"(r[{rn}]{'+' if w & 0x800000 else '-'}{delta}u)"
            kind = (w>>5)&3
            if w & 0x100000:
                width = 1 if kind == 2 else 2
                expr = f"rd(s,{address},{width})"
                if kind in (2, 3):
                    expr = f"sext({expr},{width*8})"
                body = f"r[{rd}]={expr};"
            elif kind == 1:
                body = f"wr(s,{address},2,r[{rd}]);"
            else:
                raise ValueError("Unsupported ARM signed store")
        elif w & 0x0c000000 == 0 and (w & 0x02000000 or w & 0x90 != 0x90):
            op, flags = (w>>21)&15, bool(w&0x100000)
            if w & 0x2000000:
                imm, rot = w&255, (w>>7)&30
                value = ((imm>>rot)|(imm<<(32-rot)))&0xffffffff
                operand = f"{value}u"
                carry = str(value>>31) if rot else "s->c"
            else:
                if w & 0x10:
                    raise ValueError("ARM register-controlled shift is unsupported")
                shift, kind = (w>>7)&31, (w>>5)&3
                source = f"{pc+8}u" if rm == 15 else f"r[{rm}]"
                operand = f"arm_shift({source},{kind},{shift},s->c)"
                carry = f"arm_carry({source},{kind},{shift},s->c)"
            a = f"{pc+8}u" if rn == 15 else f"r[{rn}]"
            if op in (2, 4, 10, 11):
                body = f"a={a};b={operand};v=a{'-' if op in (2,10) else '+'}b;"
                if flags or op in (10, 11):
                    body += f"arithmetic_flags(s,a,b,v,{int(op in (2,10))});"
            elif op in (0, 1, 8, 9, 12, 13, 14, 15):
                expr = {0:f"{a}&b",1:f"{a}^b",8:f"{a}&b",9:f"{a}^b",12:f"{a}|b",13:"b",14:f"{a}&~b",15:"~b"}[op]
                body = f"b={operand};carry={carry};v={expr};"
                if flags or op in (8, 9):
                    body += "nz(s,v);s->c=carry;"
            else:
                raise ValueError("Unsupported ARM ALU instruction")
            if op not in (8, 9, 10, 11):
                if rd == 15:
                    raise ValueError("ARM computed PC writes require reviewed lowering")
                body += f"r[{rd}]=v;"
        else:
            raise ValueError(f"Unsupported ARM instruction {w:#010x} at {pc:#x}")
        following = self.edge(nxt)
        return (body if cond == 14 else f"if({conditions[cond]}){{{body}}}") + following, 4

    def mips(self, pc, *, slot=False):
        w = self.read(pc, 4)
        op, rs, rt, rd, sh, fn = w>>26, (w>>21)&31, (w>>16)&31, (w>>11)&31, (w>>6)&31, w&63
        imm, simm = w&65535, signed(w&65535, 16)
        a, b, nxt = f"r[{rs}]", f"r[{rt}]", pc+4
        body = ""
        if slot and (w == 0x03e00008 or op in (2,3,4,5,6,7,32,33,35,36,37)):
            raise ValueError(f"Control transfer or load in MIPS delay slot at {pc:#x}")
        if w == 0x03e00008:
            return "pc=r[31];" + self.delay(nxt) + "if(pc==0xffffffffu)return !s->failed;goto dispatch;", 4
        if op in (2, 3, 4, 5, 6, 7):
            delay = self.delay(nxt)
            nxt += 4
            target = ((pc+4)&0xf0000000)|((w&0x3ffffff)<<2) if op in (2,3) else pc+4+4*simm
            if op == 3:
                body = f"r[31]={nxt}u;" + delay + (f"service(s,{self.services[target]});" if target in self.services else self.edge(target))
            elif op == 2:
                return delay + self.edge(target), 4
            else:
                if op in (6,7) and rt:
                    raise ValueError("Invalid MIPS branch encoding")
                cond = {4:f"{a}=={b}",5:f"{a}!={b}",6:f"(int32_t){a}<=0",7:f"(int32_t){a}>0"}[op]
                body = f"taken=({cond});" + delay + f"if(taken){{{self.edge(target)}}}"
        elif op in (9, 12, 13, 14, 15, 10, 11):
            if op == 15 and rs:
                raise ValueError("Invalid MIPS LUI")
            expr = {9:f"{a}+({simm}u)",12:f"{a}&{imm}u",13:f"{a}|{imm}u",14:f"{a}^{imm}u",15:f"{imm<<16}u",10:f"(int32_t){a}<{simm}",11:f"{a}<({simm}u)"}[op]
            if rt: body = f"r[{rt}]={expr};"
        elif op in (32,33,35,36,37,40,41,43):
            width = {32:1,33:2,35:4,36:1,37:2,40:1,41:2,43:4}[op]
            address = f"({a}+({simm}u))"
            if op >= 40:
                body = f"wr(s,{address},{width},{b});"
            else:
                expr = f"rd(s,{address},{width})"
                if op in (32,33): expr = f"sext({expr},{width*8})"
                body = f"v={expr};" + (f"r[{rt}]=v;" if rt else "")
                # The callback ABI requires a NOP after every load, also on PSP/EE.
                body += self.delay(nxt, load=True)
                nxt += 4
        elif op == 0 and fn in (0,2,3,0x21,0x23,0x24,0x25,0x26,0x27,0x2a,0x2b):
            if fn in (0,2,3):
                if rs: raise ValueError("Invalid MIPS fixed shift")
                expr = {0:f"{b}<<{sh}",2:f"{b}>>{sh}",3:f"asr({b},{sh})"}[fn]
            else:
                if sh: raise ValueError("Invalid MIPS ALU encoding")
                expr = {0x21:f"{a}+{b}",0x23:f"{a}-{b}",0x24:f"{a}&{b}",0x25:f"{a}|{b}",0x26:f"{a}^{b}",0x27:f"~({a}|{b})",0x2a:f"(int32_t){a}<(int32_t){b}",0x2b:f"{a}<{b}"}[fn]
            if rd: body = f"r[{rd}]={expr};"
        else:
            raise ValueError(f"Unsupported MIPS instruction {w:#x} at {pc:#x}")
        # Calls may save/restore RA using ordinary instructions. JR RA still
        # dispatches only to statically compiled continuations or the sentinel.
        return body if slot else body + self.edge(nxt), 4

    def sh(self, pc, *, slot=False):
        w = self.read(pc, 2)
        n,m = (w>>8)&15,(w>>4)&15
        nxt = pc+2
        if slot and (w == 0x000b or w>>12 in (0xa,0xb,0x9,0xd)
                     or w>>8 in (0x89,0x8b,0x8d,0x8f)):
            raise ValueError(f"Control transfer or PC-relative SH delay slot at {pc:#x}")
        if w == 0x000b:
            return "pc=s->pr;" + self.delay(nxt) + "if(pc==0xffffffffu)return !s->failed;goto dispatch;", 2
        if w>>12 in (0xa,0xb):
            delay = self.delay(nxt)
            nxt += 2
            target = pc+4+2*signed(w&4095,12)
            if w>>12 == 0xb:self.edge(nxt)
            body = f"s->pr={nxt}u;" if w>>12 == 0xb else ""
            return body+delay+self.edge(target), 2
        if w>>8 in (0x8d,0x8f):  # BT/S and BF/S sample T before the slot.
            target = pc+4+2*signed(w&255,8)
            cond = 's->t' if w>>8 == 0x8d else '!s->t'
            return (f"taken={cond};" + self.delay(nxt) +
                    f"if(taken){{{self.edge(target)}}}" + self.edge(pc+4)), 2
        if w>>8 in (0x89,0x8b):
            target=pc+4+2*signed(w&255,8)
            return f"if({'s->t' if w>>8==0x89 else '!s->t'}){{{self.edge(target)}}}"+self.edge(nxt), 2
        body = ""
        if w>>12 == 0xe: body=f"r[{n}]={signed(w&255,8)}u;"
        elif w>>12 == 0x7: body=f"r[{n}]+={signed(w&255,8)}u;"
        elif w & 0xf00f == 0x6003: body=f"r[{n}]=r[{m}];"
        elif w & 0xf00f == 0x300c: body=f"r[{n}]+=r[{m}];"
        elif w & 0xf00f == 0x3008: body=f"r[{n}]-=r[{m}];"
        elif w & 0xf00f == 0x3000: body=f"s->t=r[{n}]==r[{m}];"
        elif w & 0xf0ff == 0x002a:body=f"r[{n}]=s->pr;"
        elif w & 0xf0ff == 0x402a:body=f"s->pr=r[{n}];"
        elif w>>12 == 0xd: body=f"r[{n}]=rd(s,{((pc+4)&~3)+4*(w&255)}u,4);"
        elif w>>12 == 0x9: body=f"r[{n}]=sext(rd(s,{pc+4+2*(w&255)}u,2),16);"
        elif w>>12 == 0x5: body=f"r[{n}]=rd(s,r[{m}]+{4*(w&15)}u,4);"
        elif w>>12 == 0x1: body=f"wr(s,r[{n}]+{4*(w&15)}u,4,r[{m}]);"
        elif w & 0xf00f in (0x6000,0x6001,0x6002):
            width=1<<(w&3)
            body=f"r[{n}]=sext(rd(s,r[{m}],{width}),{width*8});"
        elif w & 0xf00f in (0x2000,0x2001,0x2002): body=f"wr(s,r[{n}],{1<<(w&3)},r[{m}]);"
        elif w & 0xf00f in (0x2008,0x2009,0x200a,0x200b):
            if w&15==8: body=f"s->t=(r[{n}]&r[{m}])==0;"
            else: body=f"r[{n}]{ {9:'&',10:'^',11:'|'}[w&15]}=r[{m}];"
        elif w>>8 in (0xc8,0xc9,0xca,0xcb):
            if w>>8==0xc8: body=f"s->t=(r[0]&{w&255}u)==0;"
            else: body=f"r[0]{ {0xc9:'&',0xca:'^',0xcb:'|'}[w>>8]}={w&255}u;"
        elif w & 0xf0ff in (0x4000,0x4001):
            body=f"s->t=(r[{n}]>>{31 if w&255==0 else 0})&1;r[{n}]{'<<' if w&255==0 else '>>'}=1;"
        elif w == 0x0009: pass
        else: raise ValueError(f"Unsupported SH instruction {w:#x} at {pc:#x}")
        return body if slot else body+self.edge(nxt),2

    def m68k(self, pc):
        w=self.read(pc,2);cursor=pc+2;pre=[];post=[]
        def extension(n):
            nonlocal cursor
            v=self.read(cursor,n,'big');cursor+=n;return v
        def ea(mode,reg,width,write=False,address_only=False):
            if mode<2:
                if address_only:raise ValueError('LEA requires a memory address')
                return ('reg',reg+(8 if mode==1 else 0))
            step=2 if width==1 and reg==7 else width
            address=f'r[{8+reg}]'
            if mode==3:
                post.append(f'r[{8+reg}]+={step}u;')
            elif mode==4:
                pre.append(f'r[{8+reg}]-={step}u;')
            elif mode==5:address=f'(r[{8+reg}]+({signed(extension(2),16)}u))'
            elif mode==7:
                if reg==0:address=f'{signed(extension(2),16)&0xffffff}u'
                elif reg==1:address=f'{extension(4)&0xffffff}u'
                elif reg==2 and not write:
                    origin=cursor;address=f'{(origin+signed(extension(2),16))&0xffffff}u'
                elif reg==4 and not write and not address_only:
                    return ('imm',extension(4 if width==4 else 2)&((1<<(8*width))-1))
                else:raise ValueError('Unsupported 68000 effective address')
            elif mode!=2:raise ValueError('68000 indexed effective addresses require reviewed lowering')
            return ('mem',address)
        def value(e,width):
            return f'rd(s,{e[1]},{width})' if e[0]=='mem' else f'{e[1]}u' if e[0]=='imm' else f'(r[{e[1]}]&{(1<<(8*width))-1}u)'
        def store(e,width,expr):
            if e[0]=='mem':return f'wr(s,{e[1]},{width},{expr});'
            if e[0]!='reg':raise ValueError('68000 destination is not writable')
            if e[1]>=8:
                if width==1:raise ValueError('Byte operations on address registers are invalid')
                return f'r[{e[1]}]='+ (f'sext({expr},16);' if width==2 else f'{expr};')
            mask=(1<<(8*width))-1
            return f'r[{e[1]}]=(r[{e[1]}]&~{mask}u)|(({expr})&{mask}u);'
        conditions=['1','0','!s->c&&!s->z','s->c||s->z','!s->c','s->c','!s->z','s->z','!s->v','s->v','!s->n','s->n','s->n==s->v','s->n!=s->v','!s->z&&s->n==s->v','s->z||s->n!=s->v']
        body=''
        if w==0x4e75:
            return 'pc=rd(s,r[15],4);r[15]+=4;if(pc==0xffffffffu)return !s->failed;goto dispatch;',2
        if w==0x4e71:pass
        elif w&0xf100==0x7000:
            reg=(w>>9)&7;body=f'r[{reg}]={signed(w&255,8)}u;m68k_nz(s,r[{reg}],4);'
        elif w>>12==6:
            cc=(w>>8)&15;delta=signed(w&255,8) if w&255 else signed(extension(2),16)
            target=pc+2+delta
            if cc==1:
                self.edge(cursor);body=f'wr(s,(r[15]-=4u),4,{cursor}u);'+self.edge(target)
                return body,cursor-pc
            body=f'if({conditions[cc]}){{{self.edge(target)}}}'
            if cc==0:return self.edge(target),cursor-pc
        elif w&0xf0f8==0x50c8:
            cc=(w>>8)&15;reg=w&7;target=pc+2+signed(extension(2),16)
            body=f'if(!({conditions[cc]})){{r[{reg}]=(r[{reg}]&0xffff0000u)|((r[{reg}]-1u)&65535u);if((r[{reg}]&65535u)!=65535u){{{self.edge(target)}}}}}'
        elif w&0xf1c0==0x41c0:
            e=ea((w>>3)&7,w&7,4,address_only=True)
            body=f'r[{8+((w>>9)&7)}]={e[1]};'
        elif w>>12 in (1,2,3):
            width={1:1,2:4,3:2}[w>>12]
            source=ea((w>>3)&7,w&7,width)
            source_pre=''.join(pre);source_post=''.join(post);pre.clear();post.clear()
            dest=ea((w>>6)&7,(w>>9)&7,width,write=True)
            body=source_pre+f'v={value(source,width)};'+source_post+''.join(pre)+store(dest,width,'v')+''.join(post)
            pre.clear();post.clear()
            if dest[0]!='reg' or dest[1]<8:body+=f'm68k_nz(s,v,{width});'
        elif w&0xff00 in (0x0000,0x0200,0x0400,0x0600,0x0a00,0x0c00):
            size=(w>>6)&3
            if size==3:raise ValueError('68000 status-register operations are unsupported')
            width=1<<size;immediate=extension(4 if width==4 else 2)&((1<<(8*width))-1)
            dest=ea((w>>3)&7,w&7,width,write=True);op=w&0xff00
            body=f'a={value(dest,width)};b={immediate}u;'
            mark={0:'|',0x200:'&',0x400:'-',0x600:'+',0xa00:'^',0xc00:'-'}[op]
            body+=f'v=a{mark}b;'
            if op!=0xc00:body+=store(dest,width,'v')
            body+=f'm68k_flags(s,a,b,v,{width},{int(op in (0x400,0xc00))});' if op in (0x400,0x600,0xc00) else f'm68k_nz(s,v,{width});'
        elif w&0xf000==0x5000 and w&0xc0!=0xc0:
            width=1<<((w>>6)&3);dest=ea((w>>3)&7,w&7,width,write=True);n=(w>>9)&7 or 8;sub=bool(w&0x100)
            if dest[0]=='reg' and dest[1]>=8:
                if width==1:raise ValueError('Invalid byte quick operation on address register')
                body=f'r[{dest[1]}]{"-" if sub else "+"}={n}u;'
            else:
                body=f'a={value(dest,width)};b={n}u;v=a{ "-" if sub else "+"}b;'+store(dest,width,'v')+f'm68k_flags(s,a,b,v,{width},{int(sub)});'
        elif w&0xff00 in (0x4200,0x4a00):
            if w&0xc0==0xc0:raise ValueError('Invalid 68000 CLR/TST size')
            width=1<<((w>>6)&3);dest=ea((w>>3)&7,w&7,width,write=w&0xff00==0x4200)
            body='v=0;'+store(dest,width,'v') if w&0xff00==0x4200 else f'v={value(dest,width)};'
            body+=f'm68k_nz(s,v,{width});'
        elif w&0xf000==0xe000 and not w&0x20 and w&0xc0!=0xc0 and (w>>3)&3==1:
            width=1<<((w>>6)&3);reg=w&7;count=(w>>9)&7 or 8;left=bool(w&0x100);bits=8*width;mask=(1<<bits)-1
            body=f'a=r[{reg}]&{mask}u;v=a{ "<<" if left else ">>"}{count};'
            body+=store(('reg',reg),width,'v')+f'm68k_nz(s,v,{width});s->c=(a>>{bits-count if left else count-1})&1u;'
        else:raise ValueError(f'Unsupported 68000 instruction {w:#06x} at {pc:#x}')
        return ''.join(pre)+body+''.join(post)+self.edge(cursor),cursor-pc

    def huc(self, pc):
        op=self.read(pc,1);cursor=pc+1
        def byte():
            nonlocal cursor
            v=self.read(cursor,1);cursor+=1;return v
        def address():
            nonlocal cursor
            v=self.read(cursor,2,'little');cursor+=2;return v
        def operand(mode):
            if mode=='imm':return f'{byte()}u'
            if mode.startswith('zp'):
                b=byte();offset=f'({b}u+r[{1 if mode=="zpx" else 2}])&255u' if mode!='zp' else f'{b}u'
                a=f'(0x2000u+({offset}))'
            else:
                b=address();a=f'(({b}u+r[{1 if mode=="absx" else 2}])&65535u)' if mode!='abs' else f'{b}u'
            return a
        branches={0x10:'!s->n',0x30:'s->n',0x50:'!s->v',0x70:'s->v',0x90:'!s->c',0xb0:'s->c',0xd0:'!s->z',0xf0:'s->z',0x80:'1'}
        if op in branches:
            delta=signed(byte(),8);target=cursor+delta;condition=branches[op]
            if op==0x80:return self.edge(target),cursor-pc
            return f'if({condition}){{{self.edge(target)}}}'+self.edge(cursor),cursor-pc
        if op==0x60:return 'pc=hpop(s);pc|=hpop(s)<<8;pc=(pc+1)&65535u;if(pc==65535u)return !s->failed;goto dispatch;',1
        if op in (0x20,0x4c):
            target=address()
            body=''
            if op==0x20:
                self.edge(cursor);body=f'hpush(s,{(cursor-1)>>8});hpush(s,{(cursor-1)&255});'
            return body+self.edge(target),cursor-pc
        loads={0xa9:(0,'imm'),0xa5:(0,'zp'),0xb5:(0,'zpx'),0xad:(0,'abs'),0xbd:(0,'absx'),0xb9:(0,'absy'),
               0xa2:(1,'imm'),0xa6:(1,'zp'),0xb6:(1,'zpy'),0xae:(1,'abs'),0xbe:(1,'absy'),
               0xa0:(2,'imm'),0xa4:(2,'zp'),0xb4:(2,'zpx'),0xac:(2,'abs'),0xbc:(2,'absx')}
        stores={0x85:(0,'zp'),0x95:(0,'zpx'),0x8d:(0,'abs'),0x9d:(0,'absx'),0x99:(0,'absy'),
                0x86:(1,'zp'),0x96:(1,'zpy'),0x8e:(1,'abs'),0x84:(2,'zp'),0x94:(2,'zpx'),0x8c:(2,'abs'),
                0x64:(None,'zp'),0x74:(None,'zpx'),0x9c:(None,'abs'),0x9e:(None,'absx')}
        body=''
        if op in loads:
            reg,mode=loads[op];value=operand(mode);value=value if mode=='imm' else f'rd(s,{value},1)'
            body=f'r[{reg}]={value};h_nz(s,r[{reg}]);'
        elif op in stores:
            reg,mode=stores[op];a=operand(mode);body=f'wr(s,{a},1,'+(f'r[{reg}]' if reg is not None else '0')+');'
        elif op&0x1f in (9,5,0x15,0xd,0x1d,0x19) and op>>5 in (0,1,2,3,5,6,7):
            family=op>>5;mode={9:'imm',5:'zp',0x15:'zpx',0xd:'abs',0x1d:'absx',0x19:'absy'}[op&0x1f]
            if family==5:raise ValueError('Unsupported HuC6280 ALU encoding')
            value=operand(mode);value=value if mode=='imm' else f'rd(s,{value},1)';body=f'a=r[0];b={value};'
            if family in (0,1,2):body+=f'r[0]=a{ {0:"|",1:"&",2:"^"}[family]}b;h_nz(s,r[0]);'
            elif family in (3,7):body+=f'r[0]=h_arithmetic(s,a,b,{int(family==7)});'
            elif family==6:body+='v=(a-b)&255u;h_nz(s,v);s->c=a>=b;'
        elif op in (0xc0,0xc4,0xcc,0xe0,0xe4,0xec):
            reg=1 if op>=0xe0 else 2;mode='imm' if op&15==0 else 'zp' if op&15==4 else 'abs';value=operand(mode);value=value if mode=='imm' else f'rd(s,{value},1)'
            body=f'a=r[{reg}];b={value};h_nz(s,(a-b)&255u);s->c=a>=b;'
        elif op in (0xe8,0xca,0xc8,0x88,0x1a,0x3a):
            reg={0xe8:1,0xca:1,0xc8:2,0x88:2,0x1a:0,0x3a:0}[op];mark='+' if op in (0xe8,0xc8,0x1a) else '-';body=f'r[{reg}]=(r[{reg}]{mark}1u)&255u;h_nz(s,r[{reg}]);'
        elif op in (0x0a,0x4a,0x2a,0x6a):
            left=op in (0xa,0x2a);body=f'a=r[0];carry=s->c;s->c=(a>>{7 if left else 0})&1;'
            body+=f'r[0]=((a{ "<<" if left else ">>"}1)'+(' | carry' if op==0x2a else ' | (carry<<7)' if op==0x6a else '')+')&255u;h_nz(s,r[0]);'
        elif op in (0xaa,0x8a,0xa8,0x98,0xba,0x9a):
            dest,source={0xaa:(1,0),0x8a:(0,1),0xa8:(2,0),0x98:(0,2),0xba:(1,3),0x9a:(3,1)}[op];body=f'r[{dest}]=r[{source}]&255u;'+('' if op==0x9a else f'h_nz(s,r[{dest}]);')
        elif op in (0x48,0xda,0x5a):body=f'hpush(s,r[{ {0x48:0,0xda:1,0x5a:2}[op]}]);'
        elif op in (0x68,0xfa,0x7a):
            reg={0x68:0,0xfa:1,0x7a:2}[op];body=f'r[{reg}]=hpop(s);h_nz(s,r[{reg}]);'
        elif op in (3,0x13,0x23):body=f'wr(s,{ {3:0,0x13:2,0x23:3}[op]},1,{byte()}u);'
        elif op==0x53:body=f'h_mpr(s,{byte()}u,r[0]);'
        elif op==0x18:body='s->c=0;'
        elif op==0x38:body='s->c=1;'
        elif op==0xb8:body='s->v=0;'
        elif op in (0xea,0xd8,0x78,0x58,0xd4,0x54):pass
        else:raise ValueError(f'Unsupported HuC6280 instruction {op:#04x} at {pc:#x}')
        return body+self.edge(cursor),cursor-pc

    def translate(self, name="guest_run"):
        decoder = self.arm if self.arch == "arm" else self.mips if self.arch == "mips" else self.sh if self.arch in ("sh2","sh4") else self.m68k if self.arch=='m68k' else self.huc if self.arch=='huc6280' else None
        if decoder is None:
            raise ValueError("This architecture's callback lowering is not implemented")
        while self.pending:
            pc = self.pending.popleft()
            if pc in self.slots:
                raise ValueError(f"Control flow enters a delay slot at {pc:#x}")
            if pc in self.blocks: continue
            if len(self.blocks) >= 20000:
                raise ValueError("Static callback instruction budget exceeded")
            body,n = decoder(pc)
            self.own(pc,n)
            self.blocks[pc] = body
        lines=[f"static int {name}(Cpu *s,unsigned budget){{", "uint32_t *r=s->r,pc=s->pc,a=0,b=0,v=0,carry=0,taken=0;",
               "(void)taken;(void)a;(void)b;(void)v;(void)carry;(void)r;goto dispatch;", "dispatch: if(s->failed)return 0;switch(pc){"]
        lines += [f"case {p}u:goto p{p:x};" for p in sorted(self.blocks)]
        lines += ['default:return fail(s,"Unreviewed callback return/entry");}', *(
            f'p{p:x}:if(!budget--)return fail(s,"Callback instruction budget exhausted");{body}if(s->failed)return 0;'
            for p,body in sorted(self.blocks.items())), "}"]
        return "\n".join(lines)+"\n", {"architecture":self.arch,"instructions":len(self.blocks),"cpu_interpreter":False}
