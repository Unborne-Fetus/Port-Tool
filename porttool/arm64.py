"""AArch64 instructions lowered to C at build time; no runtime opcode decoder.

The CPU layer knows registers, flags, addresses and control flow. It knows no
game names or console APIs. Unsupported instructions stop generation.
"""
from __future__ import annotations
import re
import capstone
from capstone import arm64 as A


class UnsupportedARM64(ValueError):
    pass


CONDITIONS={1:'(c->nzcv&4)',2:'!(c->nzcv&4)',3:'(c->nzcv&2)',4:'!(c->nzcv&2)',5:'(c->nzcv&8)',6:'!(c->nzcv&8)',7:'(c->nzcv&1)',8:'!(c->nzcv&1)',9:'((c->nzcv&2)&&!(c->nzcv&4))',10:'(!(c->nzcv&2)||(c->nzcv&4))',11:'(((c->nzcv>>3)&1)==(c->nzcv&1))',12:'(((c->nzcv>>3)&1)!=(c->nzcv&1))',13:'(!(c->nzcv&4)&&(((c->nzcv>>3)&1)==(c->nzcv&1)))',14:'((c->nzcv&4)||(((c->nzcv>>3)&1)!=(c->nzcv&1)))',15:'1',16:'1'}


def decoder():
    result=capstone.Cs(capstone.CS_ARCH_ARM64,capstone.CS_MODE_LITTLE_ENDIAN)
    result.detail=True
    return result


class Lowerer:
    def __init__(self, instruction):
        self.i=instruction;self.ops=instruction.operands

    def fail(self):
        i=self.i
        raise UnsupportedARM64(f"Unsupported ARM64 at 0x{i.address:x}: {i.mnemonic} {i.op_str}")

    def name(self,reg):return self.i.reg_name(reg)
    def width(self,reg):
        n=self.name(reg)
        return 32 if n.startswith('w') or n.startswith('s') else 64
    def index(self,reg):
        n=self.name(reg)
        if n=='fp':return 29
        if n=='lr':return 30
        if re.fullmatch(r'[xw][0-9]+',n):return int(n[1:])
        self.fail()
    def reg(self,reg):
        n=self.name(reg)
        if n in ('xzr','wzr'):return '0ull'
        if n in ('sp','wsp'):value='c->sp'
        else:value=f'c->x[{self.index(reg)}]'
        return f'((uint32_t){value})' if n.startswith('w') else value
    def write(self,reg,value):
        n=self.name(reg)
        if n in ('xzr','wzr'):return '(void)0;'
        dest='c->sp' if n in ('sp','wsp') else f'c->x[{self.index(reg)}]'
        return dest+' = '+(f'(uint32_t)({value})' if n.startswith('w') else f'(uint64_t)({value})')+';'
    def val(self,op):
        if op.type==A.ARM64_OP_IMM:value=f'UINT64_C(0x{op.imm&0xffffffffffffffff:x})'
        elif op.type==A.ARM64_OP_REG:value=self.reg(op.reg)
        else:self.fail()
        ext=op.ext
        casts={A.ARM64_EXT_UXTB:'uint8_t',A.ARM64_EXT_UXTH:'uint16_t',A.ARM64_EXT_UXTW:'uint32_t',A.ARM64_EXT_UXTX:'uint64_t',A.ARM64_EXT_SXTB:'int8_t',A.ARM64_EXT_SXTH:'int16_t',A.ARM64_EXT_SXTW:'int32_t',A.ARM64_EXT_SXTX:'int64_t'}
        if ext in casts:value=f'((uint64_t)({casts[ext]})({value}))'
        if op.shift.value:
            shift=op.shift.value
            if op.shift.type==A.ARM64_SFT_LSL:value=f'(({value})<<{shift})'
            elif op.shift.type==A.ARM64_SFT_LSR:value=f'(({value})>>{shift})'
            elif op.shift.type==A.ARM64_SFT_ASR:
                typ='int32_t' if op.type==A.ARM64_OP_REG and self.width(op.reg)==32 else 'int64_t'
                value=f'(({typ})({value})>>{shift})'
            elif op.shift.type==A.ARM64_SFT_ROR:value=f'a64_ror({value},{shift},{self.width(op.reg)})'
            else:self.fail()
        return value
    def condition(self):
        if self.i.cc not in CONDITIONS:self.fail()
        return CONDITIONS[self.i.cc]
    def address(self,op):
        if op.type==A.ARM64_OP_IMM:return f'(c->base+UINT64_C(0x{op.imm:x}))'
        if op.type!=A.ARM64_OP_MEM:self.fail()
        value=self.reg(op.mem.base)
        if op.mem.index:
            class Operand:pass
            idx=Operand();idx.type=A.ARM64_OP_REG;idx.reg=op.mem.index;idx.ext=op.ext;idx.shift=op.shift
            value=f'({value}+{self.val(idx)})'
        return f'({value}+INT64_C({op.mem.disp}))'

    def lower(self):
        i=self.i;m=i.mnemonic;o=self.ops
        if m in ('nop','hint','prfm','prfum','isb','dmb','dsb'):return ['(void)0;']
        if m in ('adr','adrp'):return [self.write(o[0].reg,f'c->base+UINT64_C(0x{o[1].imm:x})')]
        if m in ('mov','movz','movn','movk'):
            v=self.val(o[1]);bits=self.width(o[0].reg)
            if m=='movn':v=f'~({v})'
            if m=='movk':v=f'(({self.reg(o[0].reg)}&~(UINT64_C(0xffff)<<{o[1].shift.value}))|({v}))'
            return [self.write(o[0].reg,v)]
        if m in ('cmp','cmn','tst'):
            bits=self.width(o[0].reg);a,b=self.val(o[0]),self.val(o[1])
            if m=='tst':return [f'a64_flags_logic(c,({a})&({b}),{bits});']
            return [f'(void)a64_flags_{"sub" if m=="cmp" else "add"}(c,{a},{b},{bits});']
        if m in ('add','adds','sub','subs','adc','adcs','sbc','sbcs'):
            a,b=self.val(o[1]),self.val(o[2]);bits=self.width(o[0].reg)
            if m in ('adc','adcs','sbc','sbcs'):
                v=f'a64_carry(c,{a},{b},{bits},{1 if m.startswith("sbc") else 0},{1 if m.endswith("s") else 0})'
            elif m.endswith('s'):v=f'a64_flags_{"sub" if m.startswith("sub") else "add"}(c,{a},{b},{bits})'
            else:v=f'({a}){"-" if m=="sub" else "+"}({b})'
            return [self.write(o[0].reg,v)]
        if m in ('neg','negs','mvn'):
            a=self.val(o[1]);v=f'~({a})' if m=='mvn' else (f'a64_flags_sub(c,0,{a},{self.width(o[0].reg)})' if m=='negs' else f'0-({a})')
            return [self.write(o[0].reg,v)]
        if m in ('and','ands','orr','orn','eor','eon','bic','bics'):
            a,b=self.val(o[1]),self.val(o[2]);operator={'and':'&','ands':'&','orr':'|','orn':'|','eor':'^','eon':'^','bic':'&','bics':'&'}[m]
            if m in ('orn','eon','bic','bics'):b=f'~({b})'
            v=f'({a}){operator}({b})';result=[self.write(o[0].reg,v)]
            if m in ('ands','bics'):result.append(f'a64_flags_logic(c,{self.reg(o[0].reg)},{self.width(o[0].reg)});')
            return result
        if m in ('mul','madd','msub','mneg','umull','smull','umaddl','smaddl','umsubl','smsubl'):
            a,b=self.val(o[1]),self.val(o[2])
            if m in ('smull','smaddl','smsubl'):a,b=f'(int64_t)(int32_t)({a})',f'(int64_t)(int32_t)({b})'
            if m in ('umull','umaddl','umsubl'):a,b=f'(uint64_t)(uint32_t)({a})',f'(uint64_t)(uint32_t)({b})'
            product=f'((uint64_t)({a})*(uint64_t)({b}))'
            if m in ('madd','umaddl','smaddl'):v=product+'+'+self.val(o[3])
            elif m in ('msub','umsubl','smsubl'):v=self.val(o[3])+'-'+product
            elif m=='mneg':v='0-'+product
            else:v=product
            return [self.write(o[0].reg,v)]
        if m in ('udiv','sdiv'):
            return [self.write(o[0].reg,f'a64_div({self.val(o[1])},{self.val(o[2])},{self.width(o[0].reg)},{1 if m=="sdiv" else 0})')]
        if m in ('lsl','lsr','asr','ror'):
            bits=self.width(o[0].reg);a,b=self.val(o[1]),f'({self.val(o[2])}&{bits-1})'
            if m=='ror':v=f'a64_ror({a},{b},{bits})'
            elif m=='asr':v=f'((int{bits}_t)({a})>>{b})'
            else:v=f'({a}){"<<" if m=="lsl" else ">>"}{b}'
            return [self.write(o[0].reg,v)]
        if m in ('uxtb','uxth','sxtb','sxth','sxtw'):
            cast={'uxtb':'uint8_t','uxth':'uint16_t','sxtb':'int8_t','sxth':'int16_t','sxtw':'int32_t'}[m]
            return [self.write(o[0].reg,f'({cast})({self.val(o[1])})')]
        if m in ('ubfx','sbfx','ubfiz','sbfiz','bfi','bfxil'):
            src=self.val(o[1]);start=o[2].imm;width=o[3].imm;mask=(1<<width)-1
            if m=='ubfx':v=f'(({src}>>{start})&UINT64_C(0x{mask:x}))'
            elif m=='sbfx':v=f'a64_sign(({src}>>{start}),{width})'
            elif m=='ubfiz':v=f'(({src}&UINT64_C(0x{mask:x}))<<{start})'
            elif m=='sbfiz':v=f'(a64_sign({src},{width})<<{start})'
            elif m=='bfi':v=f'(({self.reg(o[0].reg)}&~UINT64_C(0x{mask<<start:x}))|(({src}&UINT64_C(0x{mask:x}))<<{start}))'
            else:v=f'(({self.reg(o[0].reg)}&~UINT64_C(0x{mask:x}))|(({src}>>{start})&UINT64_C(0x{mask:x})))'
            return [self.write(o[0].reg,v)]
        if m in ('csel','csinc','csinv','csneg'):
            a,b=self.val(o[1]),self.val(o[2])
            if m=='csinc':b=f'({b})+1'
            elif m=='csinv':b=f'~({b})'
            elif m=='csneg':b=f'0-({b})'
            return [self.write(o[0].reg,f'({self.condition()})?({a}):({b})')]
        if m in ('cset','csetm','cinc','cinv','cneg'):
            yes='1' if m=='cset' else 'UINT64_MAX'
            no='0'
            if m in ('cinc','cinv','cneg'):
                no=self.val(o[1]);yes=f'({no})+1' if m=='cinc' else ('~('+no+')' if m=='cinv' else '0-('+no+')')
            return [self.write(o[0].reg,f'({self.condition()})?({yes}):({no})')]
        if m in ('ccmp','ccmn'):
            return [f'if({self.condition()}) (void)a64_flags_{"sub" if m=="ccmp" else "add"}(c,{self.val(o[0])},{self.val(o[1])},{self.width(o[0].reg)}); else c->nzcv={o[2].imm};']
        if m in ('clz','rbit','rev','rev16','rev32'):
            return [self.write(o[0].reg,f'a64_bits({self.val(o[1])},{self.width(o[0].reg)},{dict(clz=0,rbit=1,rev=2,rev16=3,rev32=4)[m]})')]
        if m.startswith(('ldr','ldur','ldar','str','stur','stlr')) or m in ('ldp','stp','ldnp','stnp'):
            pair=m in ('ldp','stp','ldnp','stnp');loading=m.startswith('ld');memop=o[2] if pair else o[1]
            if self.name(o[0].reg).startswith(('q','v','d','s')):self.fail()
            width=self.width(o[0].reg)//8
            if m.endswith(('sb','b')):width=1
            elif m.endswith(('sh','h')):width=2
            elif m.endswith('sw'):width=4
            signed=m.endswith(('sb','sh','sw'))
            addr=self.address(memop);result=[f'uint64_t addr={addr};']
            for j,operand in enumerate(o[:2] if pair else o[:1]):
                at=f'addr+{j*width}'
                if loading:
                    v=f'a64_load(c,{at},{width})'
                    if signed:v=f'a64_sign({v},{width*8})'
                    result.append(self.write(operand.reg,v))
                else:result.append(f'a64_store(c,{at},{width},{self.reg(operand.reg)});')
            if i.writeback:
                value=addr
                if o[-1].type==A.ARM64_OP_IMM and memop.type==A.ARM64_OP_MEM:value=f'{self.reg(memop.mem.base)}+INT64_C({o[-1].imm})'
                result.append(self.write(memop.mem.base,value))
            return result
        self.fail()


def emit_function(name,instructions):
    addresses={i.address for i in instructions};lines=[f'static void {name}(A64 *c) {{','switch(c->pc-c->base) {']
    lines += [f'case UINT64_C(0x{pc:x}): goto L_{pc:x};' for pc in sorted(addresses)]
    lines += ['default: a64_fail(c,"invalid compiled function entry");','}']
    calls=set();indirect=[];mnemonics={}
    for i in instructions:
        lower=Lowerer(i);m=i.mnemonic;o=i.operands;nextpc=i.address+4
        mnemonics[m]=mnemonics.get(m,0)+1
        lines += [f'L_{i.address:x}: {{',f'c->pc=c->base+UINT64_C(0x{i.address:x});']
        def jump(target):
            if target not in addresses:return f'c->pc=c->base+UINT64_C(0x{target:x});return;'
            check='if(!a64_backedge(c))return;' if target<=i.address else ''
            return check+f'goto L_{target:x};'
        if m=='ret':lines.append('c->pc='+ (lower.reg(o[0].reg) if o else 'c->x[30]')+';return;')
        elif m in ('br','blr'):
            if m=='blr':lines.append(f'c->x[30]=c->base+UINT64_C(0x{nextpc:x});')
            lines.append('c->pc='+lower.reg(o[0].reg)+';return;');indirect.append(i.address)
        elif m in ('b','bl'):
            target=o[0].imm
            if m=='bl':lines.append(f'c->x[30]=c->base+UINT64_C(0x{nextpc:x});c->pc=c->base+UINT64_C(0x{target:x});return;');calls.add(target)
            else:
                lines.append(jump(target))
                if target not in addresses:calls.add(target)
        elif m.startswith('b.'):
            target=o[0].imm;lines.append('if('+lower.condition()+'){'+jump(target)+'}')
            if target not in addresses:calls.add(target)
            lines.append(jump(nextpc))
        elif m in ('cbz','cbnz','tbz','tbnz'):
            v=lower.val(o[0]);target=o[-1].imm
            if m.startswith('tb'):v=f'(({v}>>{o[1].imm})&1)'
            lines.append(f'if(({v}) {"==" if m in ("cbz","tbz") else "!="} 0){{'+jump(target)+'}')
            if target not in addresses:calls.add(target)
            lines.append(jump(nextpc))
        else:
            lines+=lower.lower();lines.append(jump(nextpc))
        lines.append('}')
    lines.append('}')
    return '\n'.join(lines),calls,indirect,mnemonics

