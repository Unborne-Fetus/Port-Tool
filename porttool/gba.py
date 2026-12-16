"""Bounded ARM/Thumb control-flow evidence from a verified GBA reset target."""
from collections import deque

_CART = 0x08000000
_LIMIT = 4096


def reset_graph(path, image, limit=512):
    """Follow direct transfers and same-block PC-literal/BX transfers.

    This is disassembly only. Unresolved indirect transfers, RAM code and all
    unvisited bytes remain unknown; this result is not a translation map.
    """
    import capstone as cs
    from capstone import arm as a

    decoders = {}
    for thumb in (False, True):
        decoder = cs.Cs(cs.CS_ARCH_ARM, cs.CS_MODE_THUMB if thumb else cs.CS_MODE_ARM)
        decoder.detail = True
        decoders[thumb] = decoder
    with open(path, "rb") as source:
        source.seek(0, 2)
        end = _CART + source.tell()

        def read(address, size):
            if size <= 0 or not _CART <= address <= end-size:
                return b""
            source.seek(address-_CART)
            return source.read(size)

        initial = (image.metadata["reset_target"], False)
        pending = deque([initial])
        seen, queued = set(), {initial}
        edges, unresolved = [], []
        modes = {"arm":0, "thumb":0}
        limit = max(1, min(int(limit), _LIMIT))

        def enqueue(address, thumb, source_pc, kind):
            alignment = 2 if thumb else 4
            if not _CART+0xc0 <= address <= end-alignment or address % alignment:
                unresolved.append({"address":source_pc,"reason":"target outside the verified cartridge range"})
                return
            edges.append({"from":source_pc,"to":address,"mode":"thumb" if thumb else "arm","kind":kind})
            state = (address,thumb)
            if state not in queued:
                pending.append(state)
                queued.add(state)

        while pending and len(seen) < limit:
            address, thumb = pending.popleft()
            decoder, literals, previous_link = decoders[thumb], {}, False
            for _ in range(128):
                state = (address,thumb)
                if state in seen or len(seen) >= limit:
                    break
                data = read(address,min(4,end-address))
                ins = next(decoder.disasm(data,address,count=1),None)
                if not ins:
                    unresolved.append({"address":address,"reason":"could not decode a reachable instruction"})
                    break
                seen.add(state)
                modes["thumb" if thumb else "arm"]+=1
                next_address = address + ins.size
                ops = ins.operands
                conditional = ins.cc not in (a.ARM_CC_AL,a.ARM_CC_INVALID)
                if ins.id in (a.ARM_INS_B,a.ARM_INS_BL) and ops and ops[0].type==a.ARM_OP_IMM:
                    call = ins.id==a.ARM_INS_BL
                    enqueue(ops[0].imm,thumb,address,"call" if call else "branch")
                    if call or conditional:
                        enqueue(next_address,thumb,address,"fallthrough")
                    break
                if ins.id==a.ARM_INS_BX:
                    if not conditional and ops and ops[0].type==a.ARM_OP_REG and ops[0].reg in literals:
                        target=literals[ops[0].reg]
                        enqueue(target&~1,bool(target&1),address,"ROM literal and BX")
                        if previous_link:
                            enqueue(next_address,thumb,address,"ARM link continuation")
                    elif ops and ops[0].type==a.ARM_OP_REG and ops[0].reg==a.ARM_REG_LR and not conditional:
                        pass
                    else:
                        unresolved.append({"address":address,"reason":"unresolved ARM/Thumb exchange"})
                    if conditional:
                        enqueue(next_address,thumb,address,"fallthrough")
                    break
                if ins.id in (a.ARM_INS_BLX,a.ARM_INS_SVC,a.ARM_INS_BKPT) or a.ARM_REG_PC in ins.regs_access()[1]:
                    unresolved.append({"address":address,"reason":"indirect transfer or exception boundary"})
                    if conditional:
                        enqueue(next_address,thumb,address,"fallthrough")
                    break
                for written in ins.regs_access()[1]:
                    literals.pop(written,None)
                previous_link = (not thumb and not conditional and ins.id==a.ARM_INS_MOV and len(ops)==2
                                 and ops[0].type==a.ARM_OP_REG and ops[0].reg==a.ARM_REG_LR
                                 and ops[1].type==a.ARM_OP_REG and ops[1].reg==a.ARM_REG_PC
                                 and ops[1].shift.type==a.ARM_SFT_INVALID)
                if (not conditional and ins.id==a.ARM_INS_LDR and len(ops)==2 and ops[0].type==a.ARM_OP_REG
                        and ops[1].type==a.ARM_OP_MEM and ops[1].mem.base==a.ARM_REG_PC
                        and not ops[1].mem.index and not ins.writeback):
                    pc_base=(address+4)&~3 if thumb else address+8
                    literal=read(pc_base+ops[1].mem.disp,4)
                    if len(literal)==4:
                        literals[ops[0].reg]=int.from_bytes(literal,"little")
                address=next_address
            else:
                unresolved.append({"address":address,"reason":"basic-block sampling limit"})
        return {"instructions":modes,"edges":edges,"unresolved":unresolved,
                "truncated":bool(pending) or len(seen)>=limit,
                "scope":"Bounded static control-flow evidence; no code was executed and coverage is not established."}
