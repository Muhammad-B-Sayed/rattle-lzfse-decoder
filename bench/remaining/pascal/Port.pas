library Port;
{$mode objfpc}
uses Runtime.Lzfse;
function unpack_stream(src: PByte; n: PtrUInt; dst: PByte; cap: PtrUInt): PtrUInt; cdecl;
var used: PtrUInt;
begin
  if DecodeLzfse(src, n, dst, cap, used) then
    Result := used
  else
    Result := High(PtrUInt);
end;
exports unpack_stream;
begin
end.
