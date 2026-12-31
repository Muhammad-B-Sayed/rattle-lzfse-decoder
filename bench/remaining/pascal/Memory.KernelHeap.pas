unit Memory.KernelHeap;
{$mode objfpc}
interface
function AllocateZeroedKernelMemory(count: PtrUInt): Pointer; inline;
procedure FreeKernelMemory(p: Pointer); inline;
implementation
function AllocateZeroedKernelMemory(count: PtrUInt): Pointer;
begin
  Result := AllocMem(count);
end;
procedure FreeKernelMemory(p: Pointer);
begin
  FreeMem(p);
end;
end.
