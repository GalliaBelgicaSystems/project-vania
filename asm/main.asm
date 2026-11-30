; Metroidvania SNES slice: generated rooms + player + 2 NPCs.
; WLA-DX 65816, LoROM 64KB. Data blobs from snes_data/ (export_snes.py +
; make_sprites.py). Tilemap words are SNES-native (bits10-12 palette).
; Per-frame steps derive from snes_physics.inc (Unity port, Q8.8).
;
; Conventions: positions are Q8.8 words (pixel in high byte) unless noted.
; Every routine sets its own REP/SEP + matching .ACCU/.INDEX.

.LOROM
.ROMBANKSIZE $8000
.ROMBANKS 2

.SNESHEADER
    ID "MVSN"
    NAME "METROIDVANIA SLICE"
    LOROM
    SLOWROM
    CARTRIDGETYPE $00
    ROMSIZE $06
    SRAMSIZE $00
    COUNTRY $01
    LICENSEECODE $00
    VERSION $00
.ENDSNES

.SNESNATIVEVECTOR
    COP EmptyHandler
    BRK EmptyHandler
    ABORT EmptyHandler
    NMI VBlank
    IRQ EmptyHandler
.ENDNATIVEVECTOR

.SNESEMUVECTOR
    COP EmptyHandler
    ABORT EmptyHandler
    NMI EmptyHandler
    RESET Start
    IRQBRK EmptyHandler
.ENDEMUVECTOR

.MEMORYMAP
    DEFAULTSLOT 0
    SLOT 0 $8000 SIZE $8000 NAME "BANK"
.ENDME

.ROMBANKMAP
    BANKSTOTAL 2
    BANKSIZE $8000
    BANKS 2
.ENDRO

.EMPTYFILL $00

.INCLUDE "snes_data/snes_physics.inc"

.DEFINE MOVE_STEP MV_MOVE_SPEED/60
.DEFINE JUMP_VY $10000-(MV_JUMP_SPEED/60)
.DEFINE GRAVITY (MV_JUMP_SPEED/60)*2/MV_JUMP_DURATION_F
.DEFINE MAXFALL $0300
.DEFINE NPC_STEP $0080
.DEFINE NPC_RANGE $2800

; ---- game state lives in bank-0 work RAM ($0000-$1FFF): DBR stays $00 so
; absolute accesses hit hardware regs ($2100/$4200); ROM data uses
; explicit long/bank addressing. ----
.DEFINE JOY1 $0100
.DEFINE JOY2 $0101
.DEFINE PREV1 $0102
.DEFINE PREV2 $0103
.DEFINE EDGE2 $0104
.DEFINE NMIFLAG $0105
.DEFINE ROOMIDX $0106
.DEFINE ONGROUND $0107
.DEFINE PLAYER_X $0108
.DEFINE PLAYER_Y $010A
.DEFINE PLAYER_VY $010C
.DEFINE NPC0_X $010E
.DEFINE NPC0_DIR $0110
.DEFINE NPC0_HOME $0111
.DEFINE NPC1_X $0113
.DEFINE NPC1_DIR $0115
.DEFINE NPC1_HOME $0116
.DEFINE NPC_Y $0118
.DEFINE EDGE1 $0119
.DEFINE SCRATCH $0120
.DEFINE NPCPTR $20
.DEFINE ROOMBUF $0300
.DEFINE ROOMTM ROOMBUF+20
.DEFINE ROOMCOLL ROOMBUF+1812

.BANK 0 SLOT 0

.SECTION "MainCode" FREE
.ACCU 8
.INDEX 8

Start:
    SEI
    CLC
    XCE
    SEP #$30
    REP #$10
    .INDEX 16
    LDX #$1FFF
    TXS
    SEP #$10
    .INDEX 8
    LDA #$00
    PHA
    PLB
    REP #$20
    .ACCU 16
    LDA #$0100
    TCD
    SEP #$20
    .ACCU 8
    STZ $4200
; Zero game state: WRAM powers on with random contents on hardware.
; A garbage ROOMIDX boots into a random/garbage room, garbage input
; regs cause phantom first-frame edges, garbage NMIFLAG runs MainLoop
; before the first real NMI.
    STZ JOY1
    STZ JOY2
    STZ PREV1
    STZ PREV2
    STZ EDGE1
    STZ EDGE2
    STZ NMIFLAG
    STZ ROOMIDX
    STZ ONGROUND
    SEP #$10
    .INDEX 8
    LDX #$33
ClrRegs:
    STZ $2100,X
    DEX
    BPL ClrRegs
    LDA #$8F
    STA $2100
    REP #$10
    .INDEX 16
    LDA #$80
    STA $2115
    LDX #$0000
    STX $2116
    LDA #$00
ClrVram:
    STA $2118
    STA $2119
    INX
    BNE ClrVram
    STZ $2121
    LDX #$0200
ClrCgram:
    STZ $2122
    DEX
    BNE ClrCgram
    STZ $2102
    STZ $2103
    LDX #$0220
ClrOam:
    STZ $2104
    DEX
    BNE ClrOam
    SEP #$10
    .INDEX 8
    JSR LoadTilesOnce
    STZ ROOMIDX
    JSR LoadRoom
    LDA #$01
    STA $2105
    STZ $210B
    LDA #$04
    STA $2107
    LDA #$01
    STA $2101
    LDA #$11
    STA $212C
    LDA #$0F
    STA $2100
    LDA #$81
    STA $4200
    CLI
MainLoop:
    LDA NMIFLAG
    BEQ MainLoop
    STZ NMIFLAG
    JSR UpdatePlayer
    JSR UpdateNPCs
    JSR DrawSprites
    JSR ReadJoy
    BRA MainLoop

EmptyHandler:
    RTI

VBlank:
    PHA
    INC NMIFLAG
    PLA
    RTI

; ---------- one-time loads ----------
LoadTilesOnce:
    SEP #$30
    REP #$10
    .ACCU 8
    .INDEX 16
    LDA #$80
    STA $2115
    REP #$20
    .ACCU 16
    LDX #$0000
    STX $2116
    LDA #TilesetData
    STA $4302
    LDA #$0180
    STA $4305
    SEP #$20
    .ACCU 8
    LDA #$01
    STA $4300
    LDA #$18
    STA $4301
    LDA #:TilesetData
    STA $4304
    LDA #$01
    STA $420B
    REP #$20
    .ACCU 16
    LDX #$2000
    STX $2116
    LDA #SpritesData
    STA $4302
    LDA #$0400
    STA $4305
    SEP #$20
    .ACCU 8
    LDA #:SpritesData
    STA $4304
    LDA #$01
    STA $420B
    LDA #128
    STA $2121
    LDA #$00
    STA $4300
    LDA #$22
    STA $4301
    REP #$20
    .ACCU 16
    LDA #SpritePalData
    STA $4302
    LDA #$0020
    STA $4305
    SEP #$20
    .ACCU 8
    LDA #:SpritePalData
    STA $4304
    LDA #$01
    STA $420B
    SEP #$10
    .INDEX 8
    RTS

; ---------- load room ROOMIDX ----------
LoadRoom:
    SEP #$30
    REP #$10
    .ACCU 8
    .INDEX 16
    LDA ROOMIDX
    TAX
    LDA.L RoomBankTab,X
    STA $4304
    REP #$20
    .ACCU 16
    TXA
    AND #$00FF
    ASL A
    TAX
    LDA.L RoomAddrTab,X
    STA $4302
    LDA #$0784
    STA $4305
    SEP #$20
    .ACCU 8
    LDA #$00
    STA $2181
    LDA #$03
    STA $2182
    LDA #$00
    STA $2183
    LDA #$00
    STA $4300
    LDA #$80
    STA $4301
    LDA #$01
    STA $420B
    LDA #$80
    STA $2115
    REP #$20
    .ACCU 16
    LDA #$0400
    STA $2116
    LDA #ROOMTM
    STA $4302
    LDA #$0700
    STA $4305
    SEP #$20
    .ACCU 8
    LDA #$01
    STA $4300
    LDA #$18
    STA $4301
    LDA #$00
    STA $4304
    LDA #$01
    STA $420B
    REP #$20
    .ACCU 16
    LDA #$0700
    STA $2116
    SEP #$20
    .ACCU 8
    LDA #$00
    REP #$10
    .INDEX 16
    LDX #$0080
BlankRows:
    STA $2118
    STA $2119
    DEX
    BNE BlankRows
    SEP #$10
    .INDEX 8
    LDA ROOMBUF+3
    AND #$03
    STA SCRATCH
    ASL A
    ASL A
    ASL A
    ASL A
    STA $2121
    REP #$20
    .ACCU 16
    LDA #PalettesData
    LDX SCRATCH
    BEQ PalDone
PalAdd:
    CLC
    ADC #$0020
    DEX
    BNE PalAdd
PalDone:
    STA $4302
    LDA #$0020
    STA $4305
    SEP #$20
    .ACCU 8
    LDA #:PalettesData
    STA $4304
    LDA #$00
    STA $4300
    LDA #$22
    STA $4301
    LDA #$01
    STA $420B
    JSR ResetActors
    SEP #$10
    .INDEX 8
    RTS

; ---------- joypad: L/R follow left/right neighbors (debug cycle
; fallback), d-pad Up/Down traverse up/down exits via neighbors -----
; ROOMBUF header: +6 exit mask (L=1,R=2,U=4,D=8), +8 left, +10 right,
; +12 up, +14 down (words, $FFFF = none). Neighbor ids are 0-15.
ReadJoy:
    SEP #$30
    .ACCU 8
    .INDEX 8
WaitJoy:
    LDA $4212
    AND #$01
    BNE WaitJoy
; $4219 (JOY1H) = BYSTUDLR holds the d-pad; $4218 (JOY1L) = AXLR----.
; JOY1 must be the d-pad byte (Left=$02, Right=$01), JOY2 the AXLR byte
; (A=$80, L=$20, R=$10). Reading them unswapped left d-pad bits zero.
    LDA $4219
    STA SCRATCH
    LDA $4218
    STA SCRATCH+1
    LDA JOY1
    STA PREV1
    LDA JOY2
    STA PREV2
    LDA SCRATCH
    STA JOY1
    LDA SCRATCH+1
    STA JOY2
    LDA JOY1
    EOR PREV1
    AND JOY1
    STA EDGE1
    LDA JOY2
    EOR PREV2
    AND JOY2
    STA EDGE2
    AND #$10
    BEQ NoPrevRoom
    REP #$20
    .ACCU 16
    LDA ROOMBUF+8
    CMP #$0010
    BCC PrevNeighborOk
    SEP #$20
    .ACCU 8
    LDA ROOMIDX
    DEC A
    AND #$0F
    STA ROOMIDX
    JSR LoadRoom
    RTS
PrevNeighborOk:
    SEP #$20
    .ACCU 8
    STA ROOMIDX
    JSR LoadRoom
    RTS
NoPrevRoom:
    LDA EDGE2
    AND #$20
    BEQ NoNextRoom
    REP #$20
    .ACCU 16
    LDA ROOMBUF+10
    CMP #$0010
    BCC NextNeighborOk
    SEP #$20
    .ACCU 8
    LDA ROOMIDX
    INC A
    AND #$0F
    STA ROOMIDX
    JSR LoadRoom
    RTS
NextNeighborOk:
    SEP #$20
    .ACCU 8
    STA ROOMIDX
    JSR LoadRoom
    RTS
NoNextRoom:
    LDA EDGE1
    AND #$08
    BEQ NoUpRoom
    LDA ROOMBUF+6
    AND #$04
    BEQ NoUpRoom
    REP #$20
    .ACCU 16
    LDA ROOMBUF+12
    CMP #$0010
    BCS UpInvalid
    SEP #$20
    .ACCU 8
    STA ROOMIDX
    JSR LoadRoom
    RTS
UpInvalid:
    SEP #$20
    .ACCU 8
NoUpRoom:
    LDA EDGE1
    AND #$04
    BEQ JoyDone
    LDA ROOMBUF+6
    AND #$08
    BEQ JoyDone
    REP #$20
    .ACCU 16
    LDA ROOMBUF+14
    CMP #$0010
    BCS DownInvalid
    SEP #$20
    .ACCU 8
    STA ROOMIDX
    JSR LoadRoom
    RTS
DownInvalid:
    SEP #$20
    .ACCU 8
JoyDone:
    RTS

; ---------- probe: SCRATCH+2=X Q8.8, SCRATCH+4=Y pixel -> Z=1 free ----
ProbeSolid:
    PHP
    PHX
    REP #$30
    .ACCU 16
    .INDEX 16
    LDA SCRATCH+2
    XBA
    AND #$00FF
    LSR A
    LSR A
    LSR A
    STA SCRATCH+8
    LDA SCRATCH+4
    LSR A
    LSR A
    LSR A
    AND #$00FF
    ASL A
    ASL A
    ASL A
    ASL A
    ASL A
    CLC
    ADC SCRATCH+8
    TAX
    TXA
    LSR A
    LSR A
    LSR A
    AND #$00FF
    STA SCRATCH+8
    TXA
    AND #$0007
    STA SCRATCH+10
    SEP #$30
    .ACCU 8
    .INDEX 8
    LDY SCRATCH+8
    LDA ROOMCOLL,Y
    STA SCRATCH+11
    LDX SCRATCH+10
    LDA #$80
BitShift:
    DEX
    BMI BitDone
    LSR A
    BRA BitShift
BitDone:
    AND SCRATCH+11
    STA $011E
    STZ $011F
    PLX
    PLP
    LDA $011E
    RTS

; ---------- feet pixel y for tile column in A ----------
FloorYForX:
    SEP #$30
    .ACCU 8
    .INDEX 8
    STA SCRATCH+12
    LDY #24
FloorLoop:
    TYA
    STA SCRATCH+13
    ASL A
    ASL A
    ASL A
    CLC
    ADC #$04
    STA SCRATCH+4
    STZ SCRATCH+5
    LDA SCRATCH+12
    ASL A
    ASL A
    ASL A
    CLC
    ADC #$04
    STA SCRATCH+2
    STZ SCRATCH+3
    JSR ProbeSolid
    BEQ FloorFound
    LDY SCRATCH+13
    INY
    CPY #28
    BCC FloorLoop
    LDA #208
    RTS
FloorFound:
    LDY SCRATCH+13
    TYA
    ASL A
    ASL A
    ASL A
    RTS

; ---------- actors to spawn/anchors (NPC X stored Q8.8) ----------
ResetActors:
    SEP #$30
    .ACCU 8
    .INDEX 8
    REP #$20
    .ACCU 16
    LDA ROOMBUF+16
    AND #$00FF
    ASL A
    ASL A
    ASL A
    CLC
    ADC #$0004
    XBA
    STA PLAYER_X
    LDA ROOMBUF+16
    JSR FloorYForX
    STA PLAYER_Y+1
    STZ PLAYER_Y
    STZ PLAYER_VY
    STZ PLAYER_VY+1
    SEP #$20
    .ACCU 8
    STZ ONGROUND
    LDA ROOMBUF+16
    CLC
    ADC #$06
    CMP #30
    BCC N0Col
    LDA #24
N0Col:
    JSR FloorYForX
    STA NPC_Y
    LDA ROOMBUF+16
    CLC
    ADC #$06
    CMP #30
    BCC N0Col2
    LDA #24
N0Col2:
    ASL A
    ASL A
    ASL A
    CLC
    ADC #$04
    XBA
    REP #$20
    .ACCU 16
    STA NPC0_X
    SEP #$20
    .ACCU 8
    LDA #$01
    STA NPC0_DIR
    REP #$20
    .ACCU 16
    LDA NPC0_X
    STA NPC0_HOME
    SEP #$20
    .ACCU 8
    LDA ROOMBUF+18
    SEC
    SBC #$06
    CMP #$02
    BCS N1Col
    LDA #$07
N1Col:
    ASL A
    ASL A
    ASL A
    CLC
    ADC #$04
    XBA
    REP #$20
    .ACCU 16
    STA NPC1_X
    SEP #$20
    .ACCU 8
    LDA #$01
    STA NPC1_DIR
    REP #$20
    .ACCU 16
    LDA NPC1_X
    STA NPC1_HOME
    SEP #$20
    .ACCU 8
    RTS

; ---------- player ----------
UpdatePlayer:
    SEP #$30
    .ACCU 8
    .INDEX 8
    LDA JOY1
    AND #$02
    BEQ TryRight
    REP #$20
    .ACCU 16
    LDA PLAYER_X
    SEC
    SBC #MOVE_STEP
    STA SCRATCH+2
    JSR TryMoveX
    BRA VertMove
TryRight:
    .ACCU 8
    LDA JOY1
    AND #$01
    BEQ VertMove
    REP #$20
    .ACCU 16
    LDA PLAYER_X
    CLC
    ADC #MOVE_STEP
    STA SCRATCH+2
    JSR TryMoveX
VertMove:
    SEP #$20
    .ACCU 8
    LDA EDGE2
    AND #$80
    BEQ NoJump
    LDA ONGROUND
    BEQ NoJump
    REP #$20
    .ACCU 16
    LDA #JUMP_VY
    STA PLAYER_VY
    SEP #$20
    .ACCU 8
    STZ ONGROUND
NoJump:
    REP #$20
    .ACCU 16
    LDA PLAYER_VY
    BMI VyRise
    CLC
    ADC #GRAVITY
    CMP #MAXFALL
    BCC VyOk
    LDA #MAXFALL
    BRA VyOk
VyRise:
    CLC
    ADC #GRAVITY
VyOk:
    STA PLAYER_VY
    LDA PLAYER_Y
    CLC
    ADC PLAYER_VY
    STA PLAYER_Y
    LDA PLAYER_VY
    BMI MovingUp
    LDA PLAYER_X
    SEC
    SBC #$0300
    STA SCRATCH+2
    LDA PLAYER_Y
    XBA
    AND #$00FF
    STA SCRATCH+4
    JSR ProbeSolid
    BEQ FellThrough
    LDA PLAYER_X
    CLC
    ADC #$0300
    STA SCRATCH+2
    LDA PLAYER_Y
    XBA
    AND #$00FF
    STA SCRATCH+4
    JSR ProbeSolid
    BEQ FellThrough
    LDA PLAYER_Y
    AND #$F800
    STA PLAYER_Y
    STZ PLAYER_VY
    SEP #$20
    .ACCU 8
    LDA #$01
    STA ONGROUND
    RTS
FellThrough:
    SEP #$20
    .ACCU 8
    STZ ONGROUND
    RTS
MovingUp:
    REP #$20
    .ACCU 16
    LDA PLAYER_X
    SEC
    SBC #$0300
    STA SCRATCH+2
    LDA PLAYER_Y
    XBA
    AND #$00FF
    SEC
    SBC #$000E
    STA SCRATCH+4
    JSR ProbeSolid
    BNE Bonk
    LDA PLAYER_X
    CLC
    ADC #$0300
    STA SCRATCH+2
    LDA PLAYER_Y
    XBA
    AND #$00FF
    SEC
    SBC #$000E
    STA SCRATCH+4
    JSR ProbeSolid
    BNE Bonk
    SEP #$20
    .ACCU 8
    RTS
Bonk:
    LDA SCRATCH+4
    LSR A
    LSR A
    LSR A
    AND #$00FF
    INC A
    ASL A
    ASL A
    ASL A
    STA PLAYER_Y
    STZ PLAYER_Y+1
    STZ PLAYER_VY
    STZ PLAYER_VY+1
    SEP #$20
    .ACCU 8
    RTS

; in: SCRATCH+2 = candidate X Q8.8. Commits if free.
TryMoveX:
    REP #$20
    .ACCU 16
    LDA PLAYER_Y
    XBA
    AND #$00FF
    SEC
    SBC #$0001
    STA SCRATCH+4
    JSR ProbeSolid
    BNE BlockedX
    LDA PLAYER_Y
    XBA
    AND #$00FF
    SEC
    SBC #$0007
    STA SCRATCH+4
    JSR ProbeSolid
    BNE BlockedX
    LDA PLAYER_Y
    XBA
    AND #$00FF
    SEC
    SBC #$000D
    STA SCRATCH+4
    JSR ProbeSolid
    BNE BlockedX
    LDA SCRATCH+2
    STA PLAYER_X
BlockedX:
    RTS

; ---------- NPC patrol ----------
NpcPtrLo:
    .DB <NPC0_X,<NPC1_X
NpcPtrHi:
    .DB >NPC0_X,>NPC1_X

UpdateNPCs:
    SEP #$30
    .ACCU 8
    .INDEX 8
    LDX #$00
NpcLoop:
    LDA.L NpcPtrLo,X
    STA NPCPTR
    LDA.L NpcPtrHi,X
    STA NPCPTR+1
    LDY #$00
    LDA (NPCPTR),Y
    STA SCRATCH+2
    INY
    LDA (NPCPTR),Y
    STA SCRATCH+3
    INY
    LDA (NPCPTR),Y
    STA SCRATCH+4
    INY
    LDA (NPCPTR),Y
    STA SCRATCH+5
    INY
    LDA (NPCPTR),Y
    STA SCRATCH+6
    REP #$20
    .ACCU 16
    LDY #$02
    LDA (NPCPTR),Y
    AND #$0001
    BNE NpcRight
    LDA SCRATCH+2
    SEC
    SBC #NPC_STEP
    BRA NpcNew
NpcRight:
    LDA SCRATCH+2
    CLC
    ADC #NPC_STEP
NpcNew:
    STA SCRATCH+14
    SEC
    SBC SCRATCH+5
    BPL RangeAbs
    EOR #$FFFF
    INC A
RangeAbs:
    CMP #NPC_RANGE
    BCC RangeOk2
    JMP NpcFlip
RangeOk2:
    LDY #$02
    LDA (NPCPTR),Y
    AND #$0001
    BNE AheadR
    LDA SCRATCH+14
    SEC
    SBC #$0700
    BRA AheadDone
AheadR:
    LDA SCRATCH+14
    CLC
    ADC #$0700
AheadDone:
    STA SCRATCH+2
    LDA NPC_Y
    AND #$00FF
    SEC
    SBC #$0001
    STA SCRATCH+4
    JSR ProbeSolid
    BEQ WallOk1
    JMP NpcFlip
WallOk1:
    LDY #$02
    LDA (NPCPTR),Y
    AND #$0001
    BNE AheadR2
    LDA SCRATCH+14
    SEC
    SBC #$0700
    BRA AheadDone2
AheadR2:
    LDA SCRATCH+14
    CLC
    ADC #$0700
AheadDone2:
    STA SCRATCH+2
    LDA NPC_Y
    AND #$00FF
    SEC
    SBC #$0007
    STA SCRATCH+4
    JSR ProbeSolid
    BEQ WallOk2
    JMP NpcFlip
WallOk2:
    LDY #$02
    LDA (NPCPTR),Y
    AND #$0001
    BNE AheadR3
    LDA SCRATCH+14
    SEC
    SBC #$0700
    BRA AheadDone3
AheadR3:
    LDA SCRATCH+14
    CLC
    ADC #$0700
AheadDone3:
    STA SCRATCH+2
    LDA NPC_Y
    AND #$00FF
    STA SCRATCH+4
    JSR ProbeSolid
    BNE FloorOk
    JMP NpcFlip
FloorOk:
    LDA SCRATCH+14
    STA SCRATCH+2
    LDY #$00
    LDA SCRATCH+2
    STA (NPCPTR),Y
    INY
    SEP #$20
    .ACCU 8
    LDA SCRATCH+3
    STA (NPCPTR),Y
    REP #$20
    .ACCU 16
NpcNext:
    SEP #$20
    .ACCU 8
    INX
    CPX #$02
    BCS NpcDone
    JMP NpcLoop
NpcDone:
    RTS
NpcFlip:
    SEP #$20
    .ACCU 8
    LDY #$02
    LDA (NPCPTR),Y
    EOR #$01
    STA (NPCPTR),Y
    JMP NpcNext

; ---------- sprites: player + 2 NPCs, 16x16, tiles 0/4/8 ----------
DrawSprites:
    SEP #$30
    .ACCU 8
    .INDEX 8
    STZ $2102
    STZ $2103
    REP #$20
    .ACCU 16
    LDA PLAYER_X
    XBA
    AND #$00FF
    SEC
    SBC #$0008
    STA SCRATCH+2
    LDA PLAYER_Y
    XBA
    AND #$00FF
    SEC
    SBC #$0010
    STA SCRATCH+4
    SEP #$20
    .ACCU 8
    LDA SCRATCH+2
    STA $2104
    LDA SCRATCH+4
    STA $2104
    LDA #$00
    STA $2104
    LDA #$30
    STA $2104
    REP #$20
    .ACCU 16
    LDA NPC0_X
    XBA
    AND #$00FF
    SEC
    SBC #$0008
    STA SCRATCH+2
    SEP #$20
    .ACCU 8
    LDA SCRATCH+2
    STA $2104
    LDA NPC_Y
    SEC
    SBC #16
    STA $2104
    LDA #$04
    STA $2104
    LDA #$30
    STA $2104
    REP #$20
    .ACCU 16
    LDA NPC1_X
    XBA
    AND #$00FF
    SEC
    SBC #$0008
    STA SCRATCH+2
    SEP #$20
    .ACCU 8
    LDA SCRATCH+2
    STA $2104
    LDA NPC_Y
    SEC
    SBC #16
    STA $2104
    LDA #$08
    STA $2104
    LDA #$30
    STA $2104
    LDA #$00
    STA $2102
    LDA #$01
    STA $2103
    LDA #$2A
    STA $2104
    RTS
.ENDS

.SECTION "RoomTab" FREE
RoomBankTab:
    .DB :R00,:R01,:R02,:R03,:R04,:R05,:R06,:R07
    .DB :R08,:R09,:R10,:R11,:R12,:R13,:R14,:R15
RoomAddrTab:
    .DW R00,R01,R02,R03,R04,R05,R06,R07
    .DW R08,R09,R10,R11,R12,R13,R14,R15
.ENDS

.SECTION "Tiles" FREE
TilesetData:
    .INCBIN "snes_data/tileset.bin"
PalettesData:
    .INCBIN "snes_data/palettes.bin"
SpritesData:
    .INCBIN "snes_data/sprites.bin"
SpritePalData:
    .INCBIN "snes_data/sprite_pal.bin"
.ENDS

.SECTION "Room00" FREE
R00: .INCBIN "snes_data/rooms/room_000.bin"
.ENDS

.SECTION "Room01" FREE
R01: .INCBIN "snes_data/rooms/room_001.bin"
.ENDS

.SECTION "Room02" FREE
R02: .INCBIN "snes_data/rooms/room_002.bin"
.ENDS

.SECTION "Room03" FREE
R03: .INCBIN "snes_data/rooms/room_003.bin"
.ENDS

.SECTION "Room04" FREE
R04: .INCBIN "snes_data/rooms/room_004.bin"
.ENDS

.SECTION "Room05" FREE
R05: .INCBIN "snes_data/rooms/room_005.bin"
.ENDS

.SECTION "Room06" FREE
R06: .INCBIN "snes_data/rooms/room_006.bin"
.ENDS

.SECTION "Room07" FREE
R07: .INCBIN "snes_data/rooms/room_007.bin"
.ENDS

.SECTION "WorldBin" FREE
    .INCBIN "snes_data/world.bin"
.ENDS

.BANK 1 SLOT 0

.SECTION "Room08" FREE
R08: .INCBIN "snes_data/rooms/room_008.bin"
.ENDS

.SECTION "Room09" FREE
R09: .INCBIN "snes_data/rooms/room_009.bin"
.ENDS

.SECTION "Room10" FREE
R10: .INCBIN "snes_data/rooms/room_010.bin"
.ENDS

.SECTION "Room11" FREE
R11: .INCBIN "snes_data/rooms/room_011.bin"
.ENDS

.SECTION "Room12" FREE
R12: .INCBIN "snes_data/rooms/room_012.bin"
.ENDS

.SECTION "Room13" FREE
R13: .INCBIN "snes_data/rooms/room_013.bin"
.ENDS

.SECTION "Room14" FREE
R14: .INCBIN "snes_data/rooms/room_014.bin"
.ENDS

.SECTION "Room15" FREE
R15: .INCBIN "snes_data/rooms/room_015.bin"
.ENDS

