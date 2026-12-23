// Delphi / FreePascal 接入示例
unit HubDemo;
interface
function hub_open(app, action: PAnsiChar; outBuf: PAnsiChar; cap: Integer): Integer; cdecl; external 'hub_bridge64.dll';
function hub_state(app: PAnsiChar; outBuf: PAnsiChar; cap: Integer): Integer; cdecl; external 'hub_bridge64.dll';
function hub_health(outBuf: PAnsiChar; cap: Integer): Integer; cdecl; external 'hub_bridge64.dll';
implementation
// 调用：
//   var buf: array[0..8191] of AnsiChar;
//   hub_open(PAnsiChar('desktopdock'), PAnsiChar('main'), @buf, SizeOf(buf));
//   Memo1.Text := UTF8ToString(buf);
end.
