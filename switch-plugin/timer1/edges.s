@ Thumb-1 timing probe, English FireRed Switch revision only.
@ Enter at the two *naming* call sites via relocated, cycle-matched prefixes.
@ All logging follows the original TM1 enable / first CPU read respectively.
.syntax unified
.cpu arm7tdmi
.thumb
.text
.balign 4
.equ BOX, 0x0203fe00
.equ TM0, 0x04000100
.equ TM1, 0x04000104
.equ DMA, 0x040000b0
.equ IE,  0x04000200
.equ LCD, 0x04000000

.global start_entry
.thumb_func
start_entry:
    push {r4-r7,lr}
    ldr r5, =BOX
    movs r0,#0
    str r0,[r5,#64]             @ invalidate any earlier exit
    ldr r0,=0x02020000
    ldrh r4,[r0]                @ pre-naming gTrainerId
    bl capture
    ldr r0,=0x31533154           @ T1S1
    str r0,[r5]
    pop {r4-r7,pc}

.global read_entry
.thumb_func
read_entry:
    @ The relocated prefix pushed {r4,lr} and captured TM1 in r4.
    push {r5-r7}
    ldr r5,=BOX+64
    bl capture
    ldr r0,=0x31523154           @ T1R1
    str r0,[r5]
    pop {r5-r7}
    ldr r1,=0x0800057b           @ original post-read path incl. SeedRng, stop and TID
    bx r1

.thumb_func
capture:
    push {r4,lr}
    movs r0,#0
    str r0,[r5]
    strh r4,[r5,#12]
    @ Bracket a live TM1 read by two independent audio-clock reads.
    ldr r0,=TM0
    ldrh r1,[r0]
    ldrh r2,[r0,#4]
    ldrh r3,[r0]
    ldr r0,=LCD
    ldrh r6,[r0,#6]
    strh r1,[r5,#52]
    strh r2,[r5,#54]
    strh r3,[r5,#56]
    strh r6,[r5,#14]
    ldrh r1,[r0,#4]
    strh r1,[r5,#22]
    ldr r0,=TM1
    ldrh r1,[r0,#2]
    strh r1,[r5,#16]
    ldr r0,=0x030023a4
    ldr r1,[r0]
    str r1,[r5,#4]
    ldrh r1,[r0,#4]
    strh r1,[r5,#58]
    ldr r0,=0x030042d0
    ldr r1,[r0]
    str r1,[r5,#8]
    ldr r0,=0x0300322c
    ldrb r1,[r0]
    strh r1,[r5,#18]
    ldr r0,=0x03003014
    ldrh r1,[r0]
    strh r1,[r5,#48]
    ldr r0,=0x03002808
    ldrh r1,[r0]
    strh r1,[r5,#50]
    movs r1,#0
    str r1,[r5,#32]
    str r1,[r5,#36]
    str r1,[r5,#40]
    str r1,[r5,#44]
    ldr r0,=BOX
    cmp r0,r5
    bne do_dma
    @ Snapshot only at entry. No DMA or waits in the timed interval.
    movs r4,#0
    strh r4,[r5,#20]             @ leave DISPSTAT intact
    strh r4,[r5,#24]             @ +26 unused at entry
    str r4,[r5,#28]
    b done
do_dma:
    ldr r6,=DMA
    ldrh r0,[r6,#10]
    strh r0,[r5,#20]
    ldr r7,=IE
    ldrh r0,[r7]
    strh r0,[r5,#24]
    ldrh r0,[r7,#8]
    strh r0,[r5,#26]
    ldrh r0,[r7,#2]
    strh r0,[r5,#28]
    movs r4,#1
    ldrh r0,[r5,#14]
    cmp r0,#160
    blo done
    cmp r0,#225
    bhs done
    movs r4,#2
    ldrh r0,[r5,#16]
    cmp r0,#128
    bne done
    movs r4,#3
    ldrh r0,[r5,#20]
    lsls r0,r0,#16
    bmi done
    movs r4,#4
    movs r0,#8                  @ VBlank IRQ as fallback
    ldrh r1,[r5,#22]
    tst r0,r1
    beq done
    ldr r1,=0x101               @ DMA0 + VBlank
    ldrh r0,[r5,#28]
    tst r0,r1
    bne done
    movs r0,#0
    strh r0,[r7,#8]             @ disable dispatch, not DMA or IF generation
    strh r1,[r7]
    movs r4,r5
    adds r4,#32
sample:
    @ TM0 on lines 0/2, TM1 on 1/3. Both use the same DMA channel.
    movs r0,#4
    ands r0,r4
    ldr r1,=TM0
    adds r0,r0,r1
    str r0,[r6]
    str r4,[r6,#4]
    ldr r0,=0xe1000001          @ HBlank, IRQ, one halfword, fixed source
    str r0,[r6,#8]
    swi 2                       @ HALT; wake by DMA0 or the next VBlank
    ldr r0,=LCD
    ldrh r1,[r0,#6]
    strh r1,[r4,#2]
    ldrh r0,[r6,#10]
    lsls r0,r0,#16
    bmi timeout
    movs r0,#1
    lsls r0,r0,#8
    strh r0,[r7,#2]             @ acknowledge only our DMA0
    adds r4,#4
    movs r0,r4
    subs r0,r0,r5
    cmp r0,#48
    blo sample
    movs r4,#0
    b restore
timeout:
    movs r4,#5
restore:
    ldrh r0,[r5,#20]
    strh r0,[r6,#10]
    movs r0,#1
    lsls r0,r0,#8
    strh r0,[r7,#2]
    ldrh r0,[r5,#24]
    strh r0,[r7]
    ldrh r0,[r5,#26]
    strh r0,[r7,#8]
done:
    strh r4,[r5,#30]
    ldr r0,=0x030023a4
    ldr r1,[r0]
    str r1,[r5,#60]
    pop {r4,pc}
.ltorg
