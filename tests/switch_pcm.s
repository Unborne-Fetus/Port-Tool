/* Original Port Tool ABI probe, not a game or a replacement gameplay proof.
 * Generate stereo signed PCM in recovered ARM64 code and submit it to audout.
 */
.section .text.main,"ax",%progbits
.global main
.type main,%function
main:
    stp x29,x30,[sp,#-32]!
    mov x29,sp
    str x19,[sp,#16]
    adrp x19,samples
    add x19,x19,:lo12:samples
    mov w0,#0
1:
    tst w0,#32
    mov w1,#8192
    cneg w1,w1,eq
    strh w1,[x19,x0,lsl #1]
    add w0,w0,#1
    cmp w0,#2048
    b.lo 1b
    bl audoutInitialize
    bl audoutStartAudioOut
    adrp x0,packet
    add x0,x0,:lo12:packet
    bl audoutAppendAudioOutBuffer
    adrp x0,released
    add x0,x0,:lo12:released
    adrp x1,release_count
    add x1,x1,:lo12:release_count
    mov x2,#-1
    bl audoutWaitPlayFinish
    adrp x1,release_count
    add x1,x1,:lo12:release_count
    ldr w1,[x1]
    cmp w1,#1
    b.ne 2f
    adrp x1,released
    add x1,x1,:lo12:released
    ldr x1,[x1]
    adrp x2,packet
    add x2,x2,:lo12:packet
    cmp x1,x2
    b.ne 2f
    bl audoutStopAudioOut
    bl audoutExit
    ldr x19,[sp,#16]
    ldp x29,x30,[sp],#32
    mov w0,#0
    ret
2:
    bl abort
    b 2b
.size main,.-main
.section .data,"aw",%progbits
.balign 8
packet:
    .quad 0,samples,4096,4096,0
released:
    .quad 0
release_count:
    .word 0
.section .bss,"aw",%nobits
.balign 4096
samples:
    .skip 4096
