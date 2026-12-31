unit Runtime.Memory;
{$mode objfpc}
interface
procedure ZeroMemory(dst: Pointer; count: PtrUInt); inline;
procedure MoveMemory(dst, src: Pointer; count: PtrUInt); inline;
implementation
procedure ZeroMemory(dst: Pointer; count: PtrUInt);
begin
  FillChar(dst^, count, 0);
end;
procedure MoveMemory(dst, src: Pointer; count: PtrUInt);
begin
  Move(src^, dst^, count);
end;
end.
