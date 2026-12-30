import Model

namespace S3

def wordChar (c : Char) := c.isAlphanum || c == '_'

def lex : Nat → List Char → List String
  | _, [] => []
  | 0, _ => [""]
  | fuel + 1, c :: cs =>
    if c.isWhitespace || c.toNat == 11 || c.toNat == 12 then lex fuel cs
    else if wordChar c then
      let (rest, tail) := cs.span wordChar
      String.ofList (c :: rest) :: lex fuel tail
    else
      match cs with
      | d :: tail =>
        let op := String.ofList [c, d]
        if ["->", ">=", "<=", "==", "!="].contains op then op :: lex fuel tail
        else String.singleton c :: lex fuel cs
      | [] => [String.singleton c]

def identifier (name : String) : Bool :=
  let reserved := ("abstract as async await become box break const continue crate do dyn else " ++
    "ensures enum extern false final fn for gen ghost if impl in let loop macro match mod " ++
    "move mut override priv pub ref requires return self static struct super trait true " ++
    "try type typeof unsafe unsized use virtual where while yield").splitOn " "
  name.toList.head?.any Char.isLower && name.toList.all (fun c => !c.isUpper && wordChar c)
    && !reserved.contains name

def arg (x y token : String) : Option Arg := do
  if token = x then return .x
  if token = y then return .y
  guard (token.length ≤ 3)
  let n ← token.toNat?
  guard (n < 256 && toString n == token)
  return .lit (BitVec.ofNat 8 n)

def logic : String → Option Logic
  | "&" => some .band
  | "|" => some .bor
  | "^" => some .bxor
  | _ => none

def test : String → Option Test
  | "<" => some .lt
  | "<=" => some .le
  | ">" => some .gt
  | ">=" => some .ge
  | "==" => some .eq
  | "!=" => some .ne
  | _ => none

def result (x y : String) : List String → Option Result
  | [a] => return .arg (← arg x y a)
  | [a, op, b] => return .binary (← logic op) (← arg x y a) (← arg x y b)
  | _ => none

def parseBody (x y : String) : List String → Option Body
  | "if" :: a :: op :: b :: "{" :: rest => do
    let (yes, tail) := rest.span (· != "}")
    let "}" :: "else" :: "{" :: other := tail | none
    let (no, last) := other.span (· != "}")
    guard (last == ["}", "}"])
    return .choose (← test op) (← arg x y a) (← arg x y b) (← result x y yes) (← result x y no)
  | rest => do
    let (body, last) := rest.span (· != "}")
    guard (last == ["}"])
    return .direct (← result x y body)

def parse (source : String) : Option (String × Body) := do
  let "#" :: "[" :: "total" :: "]" :: "pub" :: "fn" :: name :: "(" ::
    x :: ":" :: "u8" :: "," :: y :: ":" :: "u8" :: ")" :: "->" :: "u8" :: tail :=
    lex source.length source.toList | none
  guard (identifier name && identifier x && identifier y && x != y)
  match tail with
  | "{" :: body => return (name, ← parseBody x y body)
  | "ensures" :: "{" :: "result" :: "≡" :: "specs" :: "." :: spec :: a :: b ::
      "}" :: "{" :: body =>
    guard (identifier spec && a == x && b == y)
    return (name, ← parseBody x y body)
  | _ => none

def Reg.num : Reg → Nat
  | .a2 => 2
  | .a3 => 3
  | .a4 => 4
  | .a5 => 5

def instText : Inst → String
  | .entry => "entry a1, 32"
  | .extui r => s!"extui a{r.num}, a{r.num}, 0, 8"
  | .movi r n => s!"movi a{r.num}, {n.toNat}"
  | .mov r => s!"mov.n a2, a{r.num}"
  | .and r t => s!"and a2, a{r.num}, a{t.num}"
  | .or r t => s!"or a2, a{r.num}, a{t.num}"
  | .xor r t => s!"xor a2, a{r.num}, a{t.num}"

def jumpName : Branch → String
  | .bgeu => "bgeu"
  | .bltu => "bltu"
  | .beq => "beq"
  | .bne => "bne"

def render : Code → List String
  | .retw => ["retw.n"]
  | .step i k => instText i :: render k
  | .jump j r t fall dest =>
    s!"{jumpName j} a{r.num}, a{t.num}, .Lelse" :: render fall ++ [".Lelse:"] ++ render dest

def assembly (name : String) (code : Code) : String :=
  let sym := "rattle_" ++ name
  String.intercalate "\n" ([
    s!".section .text.{sym},\"ax\",@progbits", ".p2align 2", s!".global {sym}",
    s!".type {sym}, @function", sym ++ ":", ".begin no-transform"] ++ render code ++
    [".end no-transform", s!".size {sym}, .-{sym}", ""])

def byte (n : Nat) := n.toUInt8

def instBytes : Inst → List UInt8
  | .entry => [0x36, 0x41, 0]
  | .extui r => [byte (16 * r.num), byte (16 * r.num), 0x74]
  | .movi r n => [byte (16 * r.num + 2), 0xa0, byte n.toNat]
  | .mov r => [0x2d, byte r.num]
  | .and r t => [byte (16 * t.num), byte (32 + r.num), 0x10]
  | .or r t => [byte (16 * t.num), byte (32 + r.num), 0x20]
  | .xor r t => [byte (16 * t.num), byte (32 + r.num), 0x30]

def opcode : Branch → Nat
  | .bgeu => 0xb0
  | .bltu => 0x30
  | .beq => 0x10
  | .bne => 0x90

def jumpOffset (n : Nat) := byte (n - 1)

def encode : Code → List UInt8
  | .retw => [0x1d, 0xf0]
  | .step i k => instBytes i ++ encode k
  | .jump j r t fall dest =>
    let skipped := encode fall
    [byte (16 * t.num + 7), byte (opcode j + r.num), jumpOffset skipped.length] ++
      skipped ++ encode dest

def certify (source text : String) : Option (List UInt8) :=
  match parse source with
  | none => none
  | some (name, body) =>
    if assembly name (compile body) = text then some (encode (compile body)) else none

theorem certified (source text : String) (bytes : List UInt8)
    (h : certify source text = some bytes) :
    ∃ name body, parse source = some (name, body) ∧
      text = assembly name (compile body) ∧ bytes = encode (compile body) ∧
      ∀ s : State, (compile body).runFor 10 s =
        some ((body.eval ((s .a2).setWidth 8) ((s .a3).setWidth 8)).setWidth 32) := by
  unfold certify at h
  split at h
  · contradiction
  next name body hp =>
    split at h
    next he =>
      refine ⟨name, body, hp, ?_, (Option.some.inj h).symm, returns_in_ten body⟩
      exact he.symm
    · contradiction
#print axioms certified

theorem displacement (r : Result) :
    let n := (encode (emitResult r)).length
    (jumpOffset n).toNat < 128 ∧ 4 + (jumpOffset n).toNat = 3 + n := by
  cases r with
  | arg a => cases a <;> simp only [emitResult, Arg.load, encode, instBytes, List.length_append,
      List.length_cons, List.length_nil] <;> decide
  | binary op a b =>
    cases op <;> cases a <;> cases b <;>
      simp only [emitResult, pair, Arg.load, encode, instBytes, List.length_append,
        List.length_cons, List.length_nil] <;> decide
#print axioms displacement

deriving instance BEq for Arg, Logic, Result, Test, Body
#guard parse (include_str "../../examples/max.rt") == some ("max", maxBody)
#guard parse (include_str "../../tests/mask.rt") == some ("mask", maskBody)
#guard certify (include_str "../../examples/max.rt") (assembly "max" (compile maxBody)) ==
  some [54, 65, 0, 32, 32, 116, 48, 48, 116, 55, 178, 3, 45, 3, 29, 240, 29, 240]

end S3
