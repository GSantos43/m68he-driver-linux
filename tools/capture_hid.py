"""Temporarily observe 64-byte HID writes by the installed FURYCUBE HUB.

Requires the optional frida package. Does not modify the app or send HID data.
"""

import argparse
import time

import frida

SCRIPT = r"""
function watch(name, lengthIndex, bufferIndex) {
  let address;
  try { address = Module.getGlobalExportByName(name); }
  catch (_) { return; }
  Interceptor.attach(address, {
    onEnter(args) {
      const length = args[lengthIndex].toInt32();
      if (length !== 64 && length !== 65) return;
      try {
        const bytes = args[bufferIndex].readByteArray(length);
        const view = new Uint8Array(bytes);
        if (view[0] !== 0x09 && view[0] !== 0x03) return;
        send({api: name, hex: Array.from(view, x => x.toString(16).padStart(2, '0')).join(' ')});
      } catch (_) {}
    }
  });
}
watch('WriteFile', 2, 1);
watch('HidD_SetOutputReport', 2, 1);
watch('HidD_SetFeature', 2, 1);
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args()
    device = frida.get_local_device()
    processes = [p for p in device.enumerate_processes() if p.name.lower() == "furycube hub.exe"]
    if not processes:
        raise SystemExit("FURYCUBE HUB is not running")
    sessions = []
    for process in processes:
        try:
            session = device.attach(process.pid)
            script = session.create_script(SCRIPT)
            script.on("message", lambda msg, _data, pid=process.pid: print(pid, msg.get("payload", msg), flush=True))
            script.load()
            sessions.append((session, script))
            print("Attached to", process.pid, flush=True)
        except frida.ProcessNotFoundError:
            pass
    try:
        time.sleep(args.seconds)
    except KeyboardInterrupt:
        pass
    finally:
        for session, script in sessions:
            script.unload()
            session.detach()


if __name__ == "__main__":
    main()
