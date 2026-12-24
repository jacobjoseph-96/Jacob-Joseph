# Builds assets/arm/arm.wasm with the clang that ships with Visual Studio. No Emscripten needed.
$llvm = Get-ChildItem 'C:\Program Files\Microsoft Visual Studio\*\*\VC\Tools\Llvm\x64\bin\clang++.exe' | Select-Object -Last 1
$out = Join-Path $PSScriptRoot '..\..\assets\arm\arm.wasm'
& $llvm.FullName --target=wasm32 -std=c++20 -Oz -flto -Wall -Wextra -ffreestanding -fno-exceptions -fno-rtti -nostdlib `
  '-Wl,--no-entry' '-Wl,--strip-all' '-Wl,-z,stack-size=16384' -o $out (Join-Path $PSScriptRoot 'arm.cpp')
if ($LASTEXITCODE -eq 0) { "arm.wasm: $((Get-Item $out).Length) bytes" }
