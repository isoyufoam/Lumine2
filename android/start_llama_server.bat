@echo off
setlocal
rem ============================================================================
rem Lumine2 GGUF + mmproj startup template for llama-server (Windows CMD)
rem Set LUMINE2_GGUF_DIR before running, or place weights in ..\models\Lumine2-GGUF
rem ============================================================================

if not defined LUMINE2_GGUF_DIR (
    set "LUMINE2_GGUF_DIR=%~dp0..\models\Lumine2-GGUF"
)
if not defined MODEL_FILE (
    set "MODEL_FILE=%LUMINE2_GGUF_DIR%\Lumine2-AD-Q4_K_M.gguf"
)
if not defined MMPROJ_FILE (
    set "MMPROJ_FILE=%LUMINE2_GGUF_DIR%\mmproj-Lumine2.gguf"
)
if not defined CONTEXT_SIZE set "CONTEXT_SIZE=65536"
if not defined LLAMA_PORT set "LLAMA_PORT=18881"

@echo on
llama-server.exe ^
  -m "%MODEL_FILE%" ^
  --mmproj "%MMPROJ_FILE%" ^
  -ngl all ^
  -c %CONTEXT_SIZE% ^
  -ctk q8_0 ^
  -ctv q8_0 ^
  --flash-attn on ^
  --reasoning-format none ^
  --special ^
  --host 127.0.0.1 ^
  --port %LLAMA_PORT%
