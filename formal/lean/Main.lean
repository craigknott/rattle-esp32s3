import Checked

def main : IO UInt32 := do
  let input ← (← IO.getStdin).readToEnd
  for record in input.splitOn "\x00" do
    let [source, text] := record.splitOn "\x01" | return 2
    let some bytes := S3.certify source text | return 1
    IO.println (String.intercalate " " (bytes.map toString))
  return 0
