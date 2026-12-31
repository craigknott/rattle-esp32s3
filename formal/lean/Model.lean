import Std

namespace S3

abbrev Byte := BitVec 8
abbrev Word := BitVec 32

inductive Arg where
  | x | y | lit (n : Byte)

inductive Logic where
  | band | bor | bxor

inductive Result where
  | arg (a : Arg)
  | binary (op : Logic) (a b : Arg)

inductive Test where
  | lt | le | gt | ge | eq | ne

inductive Body where
  | direct (r : Result)
  | choose (c : Test) (a b : Arg) (yes no : Result)

def Arg.eval (x y : Byte) : Arg → Byte
  | .x => x
  | .y => y
  | .lit n => n

def Result.eval (x y : Byte) : Result → Byte
  | .arg a => a.eval x y
  | .binary .band a b => a.eval x y &&& b.eval x y
  | .binary .bor a b => a.eval x y ||| b.eval x y
  | .binary .bxor a b => a.eval x y ^^^ b.eval x y

def Test.holds (x y : Byte) : Test → Bool
  | .lt => decide (x < y)
  | .le => decide (x ≤ y)
  | .gt => decide (x > y)
  | .ge => decide (x ≥ y)
  | .eq => decide (x = y)
  | .ne => decide (x ≠ y)

def Body.eval (x y : Byte) : Body → Byte
  | .direct r => r.eval x y
  | .choose c a b yes no =>
    if c.holds (a.eval x y) (b.eval x y) then yes.eval x y else no.eval x y

inductive Reg where
  | a2 | a3 | a4 | a5
  deriving DecidableEq

abbrev State := Reg → Word

inductive Inst where
  | entry
  | extui (r : Reg)
  | movi (r : Reg) (n : Byte)
  | mov (r : Reg)
  | and (r t : Reg)
  | or (r t : Reg)
  | xor (r t : Reg)

inductive Branch where
  | bgeu | bltu | beq | bne

inductive Code where
  | retw
  | step (i : Inst) (k : Code)
  | jump (j : Branch) (r t : Reg) (fall taken : Code)

def write (s : State) (d : Reg) (v : Word) : State := fun r => if r = d then v else s r

def Inst.exec (s : State) : Inst → State
  | .entry => s
  | .extui r => write s r (((s r).setWidth 8).setWidth 32)
  | .movi r n => write s r (n.setWidth 32)
  | .mov r => write s .a2 (s r)
  | .and r t => write s .a2 (s r &&& s t)
  | .or r t => write s .a2 (s r ||| s t)
  | .xor r t => write s .a2 (s r ^^^ s t)

def Branch.taken (m n : Word) : Branch → Bool
  | .bgeu => decide (m ≥ n)
  | .bltu => decide (m < n)
  | .beq => decide (m = n)
  | .bne => decide (m ≠ n)

def Code.run : Code → State → Word
  | .retw, s => s .a2
  | .step i k, s => k.run (i.exec s)
  | .jump j r t fall dest, s =>
    if j.taken (s r) (s t) then dest.run s else fall.run s

def Code.depth : Code → Nat
  | .retw => 1
  | .step _ k => 1 + k.depth
  | .jump _ _ _ fall dest => 1 + max fall.depth dest.depth

def Arg.reg (tmp : Reg) : Arg → Reg
  | .x => .a2
  | .y => .a3
  | .lit _ => tmp

def Arg.load (tmp : Reg) (k : Code) : Arg → Code
  | .lit n => .step (.movi tmp n) k
  | _ => k

def pair (a b : Arg) (k : Reg → Reg → Code) : Code :=
  a.load .a4 (b.load .a5 (k (a.reg .a4) (b.reg .a5)))

def emitResult : Result → Code
  | .arg .x => .retw
  | .arg a => a.load .a4 (.step (.mov (a.reg .a4)) .retw)
  | .binary op a b => pair a b fun r t =>
    .step (match op with
      | .band => .and r t
      | .bor => .or r t
      | .bxor => .xor r t) .retw

def branch (r t : Reg) (yes no : Code) : Test → Code
  | .lt => .jump .bgeu r t yes no
  | .le => .jump .bltu t r yes no
  | .gt => .jump .bgeu t r yes no
  | .ge => .jump .bltu r t yes no
  | .eq => .jump .bne r t yes no
  | .ne => .jump .beq r t yes no

def lower : Body → Code
  | .direct r => emitResult r
  | .choose c a b yes no =>
    pair a b fun r t => branch r t (emitResult yes) (emitResult no) c

def compile (body : Body) : Code :=
  .step .entry (.step (.extui .a2) (.step (.extui .a3) (lower body)))

theorem result_correct (r : Result) (x y : Byte) (s : State)
    (hx : s .a2 = x.setWidth 32) (hy : s .a3 = y.setWidth 32) :
    (emitResult r).run s = (r.eval x y).setWidth 32 := by
  cases r with
  | arg a => cases a <;> simp [emitResult, Arg.load, Arg.reg, Code.run, Inst.exec, write,
      Result.eval, Arg.eval, hx, hy]
  | binary op a b =>
    cases op <;> cases a <;> cases b <;>
      simp [emitResult, pair, Arg.load, Arg.reg, Code.run, Inst.exec, write,
        Result.eval, Arg.eval, hx, hy]
#print axioms result_correct

theorem branch_correct (c : Test) (r t : Reg) (yes no : Code) (s : State)
    (a b : Byte) (ha : s r = a.setWidth 32) (hb : s t = b.setWidth 32) :
    (branch r t yes no c).run s = if c.holds a b then yes.run s else no.run s := by
  have eq : a.setWidth 32 = b.setWidth 32 ↔ a = b := by
    rw [← BitVec.toNat_inj, BitVec.toNat_setWidth_of_le (by decide),
        BitVec.toNat_setWidth_of_le (by decide), BitVec.toNat_inj]
  cases c <;> simp [branch, Code.run, Branch.taken, Test.holds, ha, hb,
    BitVec.setWidth_lt_setWidth_iff_of_le (show 8 ≤ 32 by decide),
    BitVec.setWidth_le_setWidth_iff_of_le (show 8 ≤ 32 by decide), eq, ne_eq,
    ge_iff_le, gt_iff_lt] <;>
    simp only [BitVec.lt_def, BitVec.le_def] <;> split <;> split <;> first | rfl | omega
#print axioms branch_correct

theorem lower_correct (p : Body) (x y : Byte) (s : State)
    (hx : s .a2 = x.setWidth 32) (hy : s .a3 = y.setWidth 32) :
    (lower p).run s = (p.eval x y).setWidth 32 := by
  cases p with
  | direct r => exact result_correct r x y s hx hy
  | choose c a b yes no =>
    have arms (u : State) (r t : Reg) (ux : u .a2 = x.setWidth 32)
        (uy : u .a3 = y.setWidth 32) (ur : u r = (a.eval x y).setWidth 32)
        (ut : u t = (b.eval x y).setWidth 32) :
        (branch r t (emitResult yes) (emitResult no) c).run u =
          (Body.eval x y (.choose c a b yes no)).setWidth 32 := by
      rw [branch_correct c r t _ _ u _ _ ur ut, result_correct yes x y u ux uy,
          result_correct no x y u ux uy, Body.eval]
      split <;> rfl
    cases a <;> cases b <;> simp only [lower, pair, Arg.load, Arg.reg, Code.run, Inst.exec] <;>
      apply arms <;> simp [write, hx, hy, Arg.eval]
#print axioms lower_correct

theorem compile_correct (p : Body) (s : State) :
    (compile p).run s =
      (p.eval ((s .a2).setWidth 8) ((s .a3).setWidth 8)).setWidth 32 := by
  simp only [compile, Code.run, Inst.exec]
  apply lower_correct <;> simp [write]
#print axioms compile_correct

theorem result_bound (r : Result) : (emitResult r).depth ≤ 4 := by
  cases r with
  | arg a => cases a <;> simp [emitResult, Arg.load, Code.depth]
  | binary op a b => cases a <;> cases b <;>
      simp [emitResult, pair, Arg.load, Code.depth]
#print axioms result_bound

theorem compile_bound (p : Body) : (compile p).depth ≤ 10 := by
  simp only [compile, Code.depth]
  cases p with
  | direct r => have := result_bound r; simp only [lower]; omega
  | choose c a b yes no =>
    have h (r t : Reg) : (branch r t (emitResult yes) (emitResult no) c).depth ≤ 5 := by
      have hy := result_bound yes
      have hn := result_bound no
      cases c <;> simp only [branch, Code.depth] <;> omega
    have bound := h (a.reg .a4) (b.reg .a5)
    cases a <;> cases b <;> simp only [lower, pair, Arg.load, Code.depth] <;> omega
#print axioms compile_bound

def Code.runFor : Nat → Code → State → Option Word
  | 0, _, _ => none
  | _ + 1, .retw, s => some (s .a2)
  | n + 1, .step i k, s => k.runFor n (i.exec s)
  | n + 1, .jump j r t fall dest, s =>
    (if j.taken (s r) (s t) then dest else fall).runFor n s

theorem within_depth (k : Code) (n : Nat) (s : State) (h : k.depth ≤ n) :
    k.runFor n s = some (k.run s) := by
  induction k generalizing n s with
  | retw => cases n <;> simp_all [Code.runFor, Code.depth, Code.run]
  | step i k ih =>
    simp only [Code.depth] at h
    cases n with
    | zero => omega
    | succ n => exact ih n (i.exec s) (by omega)
  | jump j r t fall dest ihf ihd =>
    simp only [Code.depth] at h
    cases n with
    | zero => omega
    | succ n =>
      simp only [Code.runFor, Code.run]
      split
      · exact ihd n s (by omega)
      · exact ihf n s (by omega)
#print axioms within_depth

theorem returns_in_ten (p : Body) (s : State) :
    (compile p).runFor 10 s =
      some ((p.eval ((s .a2).setWidth 8) ((s .a3).setWidth 8)).setWidth 32) := by
  rw [within_depth _ _ _ (compile_bound p), compile_correct]
#print axioms returns_in_ten

def maxBody : Body := .choose .lt .x .y (.arg .y) (.arg .x)

theorem max_spec (s : State) :
    (compile maxBody).runFor 10 s =
      some ((max ((s .a2).setWidth 8) ((s .a3).setWidth 8)).setWidth 32) := by
  have spec (x y : Byte) : maxBody.eval x y = max x y := by
    change (if decide (x < y) then y else x) = max x y
    simp only [BitVec.max_def, decide_eq_true_eq, BitVec.lt_def, BitVec.le_def]
    split <;> split <;> first | rfl | apply BitVec.eq_of_toNat_eq <;> omega
  rw [returns_in_ten, spec]
#print axioms max_spec

def maskBody : Body := .choose .ge .y (.lit 128)
  (.binary .bxor .x .y) (.binary .band .x (.lit 127))

theorem mask_spec (s : State) :
    (compile maskBody).runFor 10 s =
      some (BitVec.ofNat 32 (if ((s .a3).setWidth 8).toNat ≥ 128
        then ((s .a2).setWidth 8).toNat ^^^ ((s .a3).setWidth 8).toNat
        else ((s .a2).setWidth 8).toNat % 128)) := by
  have spec (x y : Byte) : (maskBody.eval x y).toNat =
      if y.toNat ≥ 128 then x.toNat ^^^ y.toNat else x.toNat % 128 := by
    change (if decide (y ≥ (128 : Byte)) then x ^^^ y else x &&& 127).toNat = _
    simp only [decide_eq_true_eq, ge_iff_le, BitVec.le_def]
    change (if 128 ≤ y.toNat then x ^^^ y else x &&& 127).toNat = _
    split
    · exact BitVec.toNat_xor _ _
    · exact Nat.and_two_pow_sub_one_eq_mod x.toNat 7
  rw [returns_in_ten, ← BitVec.ofNat_toNat, spec]
#print axioms mask_spec

def longest : Body := .choose .lt (.lit 1) (.lit 2)
  (.binary .bxor (.lit 255) (.lit 15)) (.arg .y)

example : (compile longest).runFor 9 (fun _ => 0) = none := by decide
example : (compile longest).runFor 10 (fun _ => 0) = some 240 := by decide
example : (compile maxBody).runFor 10 (fun r => if r = .a2 then 0xffffff01 else 255)
    = some 255 := by decide

end S3
