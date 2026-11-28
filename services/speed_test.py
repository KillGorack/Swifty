import time
import json
import traceback
import subprocess
import requests

from datetime import datetime

from swifty_config import read_stg, secret_path
from services.cron import CronJob, run_pending


SERVICE_NAME = "speed_test"

# All of these are settings (stg table of settings.db), loaded when the service starts: see load_settings().
SCHEDULE = ""                    # cron expression: minute hour day-of-month month day-of-week
API_URL = ""                     # where results are posted
SPEEDTEST_SERVER_LIST_URL = ""
PING_CANDIDATE_COUNT = 5         # nearest servers to ping-test each run before picking the lowest latency
PING_TIMEOUT_SECONDS = 1
SPEEDTEST_BINARY = ""            # the Ookla speedtest program


def load_settings():
    global SCHEDULE, API_URL, SPEEDTEST_SERVER_LIST_URL, PING_CANDIDATE_COUNT, PING_TIMEOUT_SECONDS, SPEEDTEST_BINARY
    cfg = read_stg("speedtest_schedule", "speedtest_results_url", "speedtest_server_list_url",
                   "speedtest_servers_to_ping", "speedtest_ping_timeout_seconds", "speedtest_program_path")
    SCHEDULE = cfg["speedtest_schedule"]
    API_URL = cfg["speedtest_results_url"]
    SPEEDTEST_SERVER_LIST_URL = cfg["speedtest_server_list_url"]
    PING_CANDIDATE_COUNT = int(cfg["speedtest_servers_to_ping"])
    PING_TIMEOUT_SECONDS = float(cfg["speedtest_ping_timeout_seconds"])
    SPEEDTEST_BINARY = cfg["speedtest_program_path"]


class SpeedTester:

    def __init__(self, queue):
        self.queue = queue


    def log(self, status, message):
        self.queue.put({
            "name": SERVICE_NAME,
            "status": status,
            "message": message
        })


    def get_server_list(self):
        """
        Fetches the full server list (nearest-first) from the
        speedtest.net web API. This is the single source of truth
        for both server selection and coordinates.
        """

        try:

            response = requests.get(
                SPEEDTEST_SERVER_LIST_URL,
                timeout=10
            )

            response.raise_for_status()

            servers = response.json()

            return [
                {
                    "id": int(server["id"]),
                    "host": server["host"],
                    "lat": float(server["lat"]),
                    "lon": float(server["lon"])
                }
                for server in servers
            ]

        except Exception as e:

            self.log(
                "NOK",
                f"Unable to get server list: {e}"
            )

        return []


    def ping_host(self, host):
        """
        Pings a single host once and returns latency in ms,
        or None if unreachable.
        """

        hostname = host.split(":")[0]

        try:

            result = subprocess.run(
                [
                    "ping",
                    "-c", "1",
                    "-W", str(PING_TIMEOUT_SECONDS),
                    hostname
                ],
                capture_output=True,
                text=True,
                timeout=PING_TIMEOUT_SECONDS + 2
            )

            if result.returncode != 0:
                return None

            for line in result.stdout.splitlines():

                if "time=" in line:

                    return float(
                        line.split("time=")[1].split()[0]
                    )

        except Exception:

            return None

        return None


    def pick_fastest_server(self, servers):
        """
        Pings the nearest PING_CANDIDATE_COUNT servers from the
        source list and returns whichever responded fastest.
        Falls back to the nearest server if all pings fail.
        """

        candidates = servers[:PING_CANDIDATE_COUNT]

        best = None
        best_latency = float("inf")

        for server in candidates:

            latency = self.ping_host(server["host"])

            if latency is not None and latency < best_latency:

                best_latency = latency
                best = server


        if best is None and candidates:

            self.log(
                "NOK",
                "All ping candidates unreachable, falling back to nearest"
            )

            best = candidates[0]


        return best


    def run_test(self):

        print("Running test")

        try:

            self.log(
                "OK",
                "Starting speed test..."
            )


            servers = self.get_server_list()

            server_info = (
                self.pick_fastest_server(servers)
                if servers
                else None
            )


            cmd = [

                SPEEDTEST_BINARY,

                "-f",
                "json",

                "--accept-license",

                "--accept-gdpr"
            ]

            if server_info:

                cmd.append(
                    f"--server-id={server_info['id']}"
                )


            result = subprocess.run(

                cmd,

                capture_output=True,

                text=True,

                timeout=180

            )


            if result.returncode != 0:

                self.log(
                    "NOK",
                    result.stderr
                )

                return None



            data = json.loads(
                result.stdout
            )


            server = data.get(
                "server",
                {}
            )


            results = {


                "download":

                    round(

                        data["download"]["bandwidth"]
                        * 8
                        / 1000000,

                        3

                    ),


                "upload":

                    round(

                        data["upload"]["bandwidth"]
                        * 8
                        / 1000000,

                        3

                    ),


                "ping":

                    data["ping"]["latency"],


                "timestamp":

                    datetime.now().strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),



                "s_id":

                    server.get("id"),


                "s_host":

                    server.get("host"),


                "s_port":

                    server.get("port"),


                "s_name":

                    server.get("name"),


                "s_location":

                    server.get("location"),


                "s_country":

                    server.get("country"),


                "s_ip":

                    server.get("ip"),



                "s_lat":

                    server_info["lat"]
                        if server_info
                        else 0.0,


                "s_lon":

                    server_info["lon"]
                        if server_info
                        else 0.0,



                "bytes_received":

                    data["download"]["bytes"],


                "bytes_sent":

                    data["upload"]["bytes"],



                "packetLoss":

                    data.get(
                        "packetLoss",
                        0
                    ),



                "result_id":

                    data.get(
                        "result",
                        {}
                    ).get("id"),



                "result_url":

                    data.get(
                        "result",
                        {}
                    ).get("screens_upload_url")

            }



            self.log(

                "OK",

                f"Complete: {results['download']} Mbps down / {results['upload']} Mbps up"

            )


            return results



        except Exception:

            self.log(
                "NOK",
                traceback.format_exc()
            )

            return None




    def post_results(self, results):

        print(results)

        try:

            with open(secret_path("key.txt")) as f:
                key_from_file = f.readline().strip()


            payload = dict(results)

            payload["key"] = key_from_file

            payload["app"] = "speedtest"

            payload["formidentifier"] = (
                "alacarte\\speedtest\\speedtest"
            )


            url = (
                f"{API_URL}"
                f"?ap=spd"
                f"&apikeyid=1"
                f"&vc={key_from_file}"
                f"&api=json"
                f"&cn=hme"
            )

            print(url)

            headers = {
                "Content-type":
                    "application/x-www-form-urlencoded",

                "Accept":
                    "text/plain"
            }


            response = requests.post(

                url,

                data=payload,

                headers=headers,

                timeout=30

            )


            response.raise_for_status()


            self.log(
                "OK",
                "Results posted"
            )


            print("POST RESPONSE:")
            print(response.text)


            return True



        except Exception:

            self.log(
                "NOK",
                traceback.format_exc()
            )

            return False




    def test_and_post(self):

        results = self.run_test()

        if results:

            self.post_results(results)




def schedule_speed_tests(queue):

    tester = SpeedTester(queue)


    tester.test_and_post()


    job = CronJob(
        SCHEDULE,
        tester.test_and_post
    )


    queue.put({

        "name": SERVICE_NAME,

        "status": "OK",

        "message":
            f"Speed test scheduled: {SCHEDULE}, next {job.next_run:%H:%M}"

    })


    return [job]




def main(queue, shutdown_event):

    load_settings()
    if not API_URL:
        queue.put({"name": SERVICE_NAME, "status": "NOK",
                   "message": "Not configured: set speedtest_results_url in settings.db (table stg), then restart."})
        shutdown_event.wait()
        return

    queue.put({

        "name": SERVICE_NAME,

        "status": "OK",

        "message":
            "Speed test service starting"

    })


    jobs = schedule_speed_tests(queue)



    while not shutdown_event.is_set():

        run_pending(jobs)

        time.sleep(1)



    queue.put({

        "name": SERVICE_NAME,

        "status": "OK",

        "message":
            "Speed test service stopped"

    })