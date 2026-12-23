"""Tiny mock Redfish BMC for testing sctl. HTTPS on 127.0.0.1:<port> or each port of <first>-<last>, basic auth root/secret.
Every port is the same BMC: the ports only give each test server its own BMC address."""
import base64, json, os, ssl, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

P = [int(x) for x in sys.argv[1].split("-")]; PORTS = range(P[0], P[-1] + 1); CERT = sys.argv[2]; KEY = sys.argv[3]
R = "/redfish/v1"
DB = {
    R: {"RedfishVersion": "1.17.0", "Vendor": "Mock", "Product": "MockBMC", "UUID": "u-1",
        "Systems": {"@odata.id": R + "/Systems"}, "Chassis": {"@odata.id": R + "/Chassis"},
        "Managers": {"@odata.id": R + "/Managers"}, "UpdateService": {"@odata.id": R + "/UpdateService"}},
    R + "/Systems": {"Members": [{"@odata.id": R + "/Systems/system"}]},
    R + "/Systems/system": {"Id": "system", "Manufacturer": "ZT", "Model": "Rack-X", "SerialNumber": "SN-MOCK", "PartNumber": "P1",
                            "BiosVersion": "1.2", "PowerState": "On", "Status": {"State": "Enabled", "Health": "OK"},
                            "BootProgress": {"LastState": "OSRunning"},
                            "Boot": {"BootSourceOverrideTarget": "None", "BootSourceOverrideEnabled": "Disabled",
                                     "BootSourceOverrideTarget@Redfish.AllowableValues": ["None", "Pxe", "Hdd", "BiosSetup", "Usb"]},
                            "Actions": {"#ComputerSystem.Reset": {"target": R + "/Systems/system/Actions/ComputerSystem.Reset"}}},
    R + "/Systems/system/Processors": {"Members": [{"@odata.id": R + "/Systems/system/Processors/cpu0"}]},
    R + "/Systems/system/Processors/cpu0": {"Id": "cpu0", "ProcessorType": "CPU", "Model": "AMD EPYC", "ProcessorId": {"EffectiveFamily": "0x1A", "EffectiveModel": "0x11", "Step": "0x0", "MicrocodeInfo": "0xb101021"}, "Status": {"Health": "OK"}},
    R + "/Systems/system/Bios": {"Attributes": {"CfgOwner": "OCI", "SmtMode": "Enabled", "XgmiSpeed": "32G"}},
    R + "/Systems/system/Bios/Settings": {"Attributes": {}},
    R + "/Systems/system/LogServices": {"Members": [{"@odata.id": R + "/Systems/system/LogServices/PostCodes"}, {"@odata.id": R + "/Systems/system/LogServices/Crashdump"}]},
    R + "/Systems/system/LogServices/PostCodes/Entries": {"Members": [{"@odata.id": R + "/Systems/system/LogServices/PostCodes/Entries/B1-%d" % i} for i in range(1, 6)]},
    R + "/Systems/system/LogServices/Crashdump/Entries": {"Members": [{"@odata.id": R + "/Systems/system/LogServices/Crashdump/Entries/7"}]},
    R + "/Systems/system/LogServices/Crashdump/Entries/7": {"Id": "7", "DiagnosticDataType": "OEM", "OEMDiagnosticDataType": "CPER", "AdditionalDataURI": R + "/Systems/system/LogServices/Crashdump/Entries/7/attachment"},
    R + "/Chassis": {"Members": [{"@odata.id": R + "/Chassis/chassis"}]},
    R + "/Chassis/chassis": {"Id": "chassis", "ChassisType": "RackMount", "Model": "X", "SerialNumber": "CH1", "Status": {"Health": "OK"},
                             "Sensors": {"@odata.id": R + "/Chassis/chassis/Sensors"}, "ThermalSubsystem": {"@odata.id": R + "/Chassis/chassis/ThermalSubsystem"},
                             "PowerSubsystem": {"@odata.id": R + "/Chassis/chassis/PowerSubsystem"},
                             "Actions": {"#Chassis.Reset": {"target": R + "/Chassis/chassis/Actions/Chassis.Reset"}}},
    R + "/Chassis/chassis/Sensors": {"Members": [{"@odata.id": R + "/Chassis/chassis/Sensors/" + n} for n in ("CPU0_Temp", "EAM0_Temp", "Inlet_Temp", "PSU0_Power")]},
    R + "/Chassis/chassis/Sensors/CPU0_Temp": {"Name": "CPU0 Temp", "Reading": 54, "ReadingUnits": "Cel", "ReadingType": "Temperature", "Status": {"Health": "OK"}},
    R + "/Chassis/chassis/Sensors/EAM0_Temp": {"Name": "EAM0 Temp", "Reading": 91, "ReadingUnits": "Cel", "ReadingType": "Temperature", "Status": {"Health": "Warning"}},
    R + "/Chassis/chassis/Sensors/Inlet_Temp": {"Name": "Inlet Temp", "Reading": 24, "ReadingUnits": "Cel", "ReadingType": "Temperature", "Status": {"Health": "OK"}},
    R + "/Chassis/chassis/Sensors/PSU0_Power": {"Name": "PSU0 Power", "Reading": 812, "ReadingUnits": "W", "ReadingType": "Power", "Status": {"Health": "OK"}},
    R + "/Chassis/chassis/ThermalSubsystem": {"LeakDetection": {"@odata.id": R + "/Chassis/chassis/ThermalSubsystem/LeakDetection"}},
    R + "/Chassis/chassis/ThermalSubsystem/LeakDetection": {"LeakDetectors": {"@odata.id": R + "/Chassis/chassis/ThermalSubsystem/LeakDetection/LeakDetectors"}},
    R + "/Chassis/chassis/ThermalSubsystem/LeakDetection/LeakDetectors": {"Members": [{"@odata.id": R + "/Chassis/chassis/ThermalSubsystem/LeakDetection/LeakDetectors/" + n} for n in ("ColdPlate0", "Manifold")]},
    R + "/Chassis/chassis/ThermalSubsystem/LeakDetection/LeakDetectors/ColdPlate0": {"Name": "ColdPlate0", "DetectorState": "OK", "Status": {"Health": "OK"}},
    R + "/Chassis/chassis/ThermalSubsystem/LeakDetection/LeakDetectors/Manifold": {"Name": "Manifold", "DetectorState": "OK", "Status": {"Health": "OK"}},
    R + "/Chassis/chassis/PowerSubsystem": {"PowerSupplies": {"@odata.id": R + "/Chassis/chassis/PowerSubsystem/PowerSupplies"}},
    R + "/Chassis/chassis/PowerSubsystem/PowerSupplies": {"Members": [{"@odata.id": R + "/Chassis/chassis/PowerSubsystem/PowerSupplies/PSU%d" % i} for i in range(3)]},
    R + "/Managers": {"Members": [{"@odata.id": R + "/Managers/bmc"}, {"@odata.id": R + "/Managers/amc0"}]},
    R + "/Managers/bmc": {"Id": "bmc", "Name": "BMC", "FirmwareVersion": "2.14.1", "Status": {"Health": "OK"}},
    R + "/Managers/amc0": {"Id": "amc0", "Name": "AMC", "ManagerType": "ManagementController", "FirmwareVersion": "0.9.3", "PowerState": "On", "Status": {"State": "Enabled", "Health": "OK"},
                           "Actions": {"#Manager.Reset": {"target": R + "/Managers/amc0/Actions/Manager.Reset"}}},
    R + "/Managers/bmc/LogServices": {"Members": []},
    R + "/UpdateService": {"MultipartHttpPushUri": R + "/UpdateService/update", "FirmwareInventory": {"@odata.id": R + "/UpdateService/FirmwareInventory"}},
    R + "/UpdateService/FirmwareInventory": {"Members": [{"@odata.id": R + "/UpdateService/FirmwareInventory/" + n} for n in ("bmc_active", "bios_active", "hpm_cpld", "lbb_cpld")]},
}
for i in range(1, 6):
    code = ["0x01", "0x19", "0x2B", "0xB2", "0xB2"][i - 1]
    DB[R + "/Systems/system/LogServices/PostCodes/Entries/B1-%d" % i] = {"Id": "B1-%d" % i, "Created": "2026-12-15T10:00:0%dZ" % i, "Message": "Boot Count: 1; Time Stamp Offset: %d.0 seconds; POST Code: %s" % (i, code), "MessageArgs": ["1", "%d" % i, code]}
for i in range(3):
    DB[R + "/Chassis/chassis/PowerSubsystem/PowerSupplies/PSU%d" % i] = {"Id": "PSU%d" % i, "Model": "PS-3300", "SerialNumber": "P%d" % i, "FirmwareVersion": "1.0%d" % (i if i < 2 else 0), "Status": {"State": "Enabled", "Health": "OK" if i else "Critical"}}
FW = {"bmc_active": "2.14.1", "bios_active": "1.2", "hpm_cpld": "0x0C", "lbb_cpld": "0x04"}
for k, v in FW.items():
    DB[R + "/UpdateService/FirmwareInventory/" + k] = {"Id": k, "Name": k, "Version": v, "Updateable": True, "Status": {"Health": "OK"}}
TASK = {}                              # port -> times the task was read since the last update
# Devices are named by the last two digits of their port. Power shelves and servers whose firmware version changes after an update. All others keep their version, like a BMC on which it did nothing.
CHANGES = {47, 72, 73, 80, 81, 82, 83, 84, 86, 88, 89, 90, 91, 92, 93}
NOTASK = {78, 79, 80, 81}      # accept an update without a task to follow
LATE = {82, 83}                    # show the new version only from the third time it is read
RESTART = {86}                       # the BMC restarts itself during the update: no answer, half an answer, then the task is gone
MISSING = {87}                       # after the update one entry is missing from the list, and no version changed
HOLD = {42, 88, 89, 90, 91, 94}    # the update runs until the test makes the file go-<device>
NULLED = {97}                        # after the update one entry has "Version": null, and no version changed
EXTRA = {98}                         # after the update there is one more entry, and no version changed
EMPTY = {99}                         # lists no firmware before the update
REFUSE, BROKEN = {41}, {40}        # does not take the image; its task ends with an error
VER = {}                               # port -> [updates so far, times the version was read since the last one]


def version(port):
    n, reads = VER.get(port, (0, 9))
    VER[port] = [n, reads + 1]
    return "1.0.%d" % (n - 1 if port in LATE and n and reads < 2 else n)


OK_AUTH = "Basic " + base64.b64encode(b"root:secret").decode()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def log_request(self, *a): print(self.command, self.path, self.server.server_address[1], flush=True)      # run.sh counts these

    def _send(self, code, obj=None, raw=None, headers=None):
        b = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/octet-stream" if raw is not None else "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def _auth(self):
        if self.headers.get("Authorization") != OK_AUTH:
            self._send(401, {"error": {"message": "auth failed"}}); return False
        return True

    def do_GET(self):
        if not self._auth(): return
        p = self.path.split("?")[0].rstrip("/") or "/"
        if p.endswith("/attachment"):
            return self._send(200, raw=b"CPER\x01\x02mock")
        if p.startswith(R + "/TaskService/Tasks/"):
            port = self.server.server_address[1] % 100; TASK[port] = n = TASK.get(port, 0) + 1
            if port in RESTART and n > 1:
                if n < 4:
                    self.close_connection = True
                    if n == 3:
                        self.send_response(200); self.send_header("Content-Length", "500"); self.end_headers(); self.wfile.write(b'{"TaskState":')
                    return
                return self._send(404, {"error": {"message": "no such task"}})
            done = n >= 2 and (port not in HOLD or os.path.exists(os.path.join(os.path.dirname(KEY), "go-%d" % port)))
            if port in BROKEN:
                return self._send(200, {"@odata.type": "#Task.v1_4_3.Task", "TaskState": "Exception", "TaskStatus": "Critical", "Messages": [{"Message": "Bad signature"}]})
            return self._send(200, {"@odata.type": "#Task.v1_4_3.Task", "TaskState": "Completed" if done else "Running", "PercentComplete": 100 if done else 40, "TaskStatus": "OK", "Messages": [{"Message": "Image activated"}] if done else []})
        port = self.server.server_address[1] % 100
        if port in CHANGES and p == R + "/UpdateService/FirmwareInventory/bmc_active":
            return self._send(200, dict(DB[p], Version=version(port)))
        if port in MISSING and p == R + "/UpdateService/FirmwareInventory" and VER.get(port, (0, 0))[0]:
            return self._send(200, {"Members": DB[p]["Members"][:-1]})
        done = VER.get(port, (0, 0))[0]
        if port in NULLED and done and p == R + "/UpdateService/FirmwareInventory/lbb_cpld":
            return self._send(200, dict(DB[p], Version=None))
        if port in EXTRA and done and p == R + "/UpdateService/FirmwareInventory":
            return self._send(200, {"Members": DB[p]["Members"] + [{"@odata.id": p + "/nic0"}]})
        if port in EXTRA and p == R + "/UpdateService/FirmwareInventory/nic0":
            return self._send(200, {"Id": "nic0", "Name": "nic0", "Version": "25.1.0", "Updateable": True, "Status": {"Health": "OK"}})
        if port in EMPTY and not done and p == R + "/UpdateService/FirmwareInventory":
            return self._send(200, {"Members": []})
        if p in DB:
            return self._send(200, DB[p])
        self._send(404, {"error": {"message": "not found " + p}})

    def do_POST(self):
        if not self._auth(): return
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n)
        if self.path.endswith("/UpdateService/update"):
            assert b'name="UpdateParameters"' in body and b'name="UpdateFile"' in body
            port = self.server.server_address[1] % 100; TASK[port] = 0
            if port in REFUSE:
                return self._send(400, {"error": {"message": "wrong image"}})
            VER[port] = [VER.get(port, (0, 9))[0] + 1, 0]
            if port in NOTASK:
                return self._send(204)
            return self._send(202, {"@odata.id": R + "/TaskService/Tasks/1", "@odata.type": "#Task.v1_4_3.Task", "TaskState": "Running"}, headers={"Location": R + "/TaskService/Tasks/1/Monitor"})
        if "Reset" in self.path:
            return self._send(204)
        self._send(404, {"error": {"message": "no POST " + self.path}})

    def do_PATCH(self):
        if not self._auth(): return
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
        p = self.path.rstrip("/")
        if p == R + "/Systems/system/Bios/Settings":
            DB[p]["Attributes"].update(body.get("Attributes", {})); return self._send(204)
        if p == R + "/Systems/system":
            DB[p]["Boot"].update(body.get("Boot", {})); return self._send(204)
        self._send(405, {"error": {"@Message.ExtendedInfo": [{"Message": "PATCH not allowed on " + p}]}})


ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(CERT, KEY)
for port in PORTS:
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
print("mock redfish on", sys.argv[1], flush=True)
threading.Event().wait()
