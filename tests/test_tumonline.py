"""Offline TUMonline token-API tests. Run with the project's Python and -I.

All HTTP and credential access is blocked; XML answers and the token are synthetic.
"""

import importlib.util
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode = True

SCRIPT = Path(__file__).resolve().parents[1] / "src" / "tum_moodle_auto.py"
SPEC = importlib.util.spec_from_file_location("tum_moodle_auto", SCRIPT)
app = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = app
SPEC.loader.exec_module(app)
tumonline = app.tumonline

TOKEN = "0123456789ABCDEF0123456789ABCDEF"
API = tumonline.API_BASE + "wbservicesbasic."

CALENDAR = """<?xml version="1.0" encoding="utf-8"?>
<events>
<event><nr>2</nr><status>FT</status>
<url>https://campus.tum.de/tumonline/wbLv.wbShowLVDetail?pStpSpNr=900002</url>
<title>Beispielmodul Endterm (INHN9999) FA</title><description>fix; Prüfungstermin; Hinweis</description>
<dtstart>2027-02-10 10:00:00</dtstart><dtend>2027-02-10 12:00:00</dtend>
<location>Hörsaal 1</location><location>Hörsaal 2</location></event>
<event><nr>1</nr><status>CANCEL</status>
<url>https://campus.tum.de/tumonline/LV?cLvNr=950001&amp;pToken=leak</url>
<title>Beispiel-Vorlesung</title><description>verschoben; Abhaltung; </description>
<dtstart>2026-12-01 08:00:00</dtstart><dtend>2026-12-01 10:00:00</dtend></event>
<event><nr>3</nr><status>FT</status><url>https://evil.example/x</url>
<title>Old talk</title><dtstart>2025-01-01 08:00:00</dtstart><dtend>2025-01-01 09:00:00</dtend></event>
</events>"""

GRADES = """<?xml version="1.0" encoding="utf-8"?>
<rowset>
<row><datum>2026-03-01</datum><lv_nummer>0000001234</lv_nummer><lv_semester>25W</lv_semester>
<lv_titel>Fiktive Grundlagen</lv_titel><pruefer_nachname>Muster</pruefer_nachname>
<uninotenamekurz>1,7</uninotenamekurz><lv_credits>5</lv_credits><pv_kand_nr>777</pv_kand_nr><exam_typ_name>Schriftlich</exam_typ_name><modus>Prüfung</modus>
<studienidentifikator>9999 99 999</studienidentifikator><studienbezeichnung>Fiktiv</studienbezeichnung>
<st_studium_nr>12345678</st_studium_nr><abschluss_name_kurz>B.Sc.</abschluss_name_kurz></row>
<row><datum>2026-08-01</datum><lv_nummer>0000005678</lv_nummer><lv_semester>26S</lv_semester>
<lv_titel>Fiktives Praktikum</lv_titel><uninotenamekurz>B</uninotenamekurz></row>
</rowset>"""

LECTURES = """<?xml version="1.0" encoding="utf-8"?>
<rowset><row><stp_sp_nr>950001</stp_sp_nr><stp_lv_nr>0000001234</stp_lv_nr>
<stp_sp_titel>Fiktive Grundlagen</stp_sp_titel><stp_lv_art_name>Vorlesung</stp_lv_art_name>
<stp_lv_art_kurz>VO</stp_lv_art_kurz><semester_name>Wintersemester 2026/27</semester_name>
<semester_id>26W</semester_id><stp_sp_sst>4</stp_sp_sst><org_name_betreut>Fiktiver Lehrstuhl</org_name_betreut>
<vortragende_mitwirkende>Muster, Max</vortragende_mitwirkende></row></rowset>"""


def error(message):
    return f'<?xml version="1.0" encoding="utf-8"?>\n<error>\n<message>{message}</message>\n</error>'


def response(url, body="", status=200, headers=None):
    result = app.requests.Response()
    result.url = url
    result.status_code = status
    result.headers.update(headers or {"Content-Type": "text/xml; charset=utf-8"})
    result._content = body.encode("utf-8") if isinstance(body, str) else body
    result._content_consumed = True
    result.encoding = "utf-8"
    return result


class FakeNet:
    """Stands in for the HTTP adapter; records URLs and answers by endpoint."""

    def __init__(self, answers):
        self.answers = answers
        self.urls = []

    def __call__(self, request, **kwargs):
        self.urls.append(request.url)
        endpoint = urlsplit(request.url).path.rsplit(".", 1)[-1]
        answer = self.answers[endpoint]
        if isinstance(answer, app.requests.Response):
            return answer
        return response(request.url, answer)


def blocked(*args, **kwargs):
    raise AssertionError("network access in an offline test")


class TumOnlineTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(app.requests.adapters.HTTPAdapter, "send", blocked)
        patcher.start()
        self.addCleanup(patcher.stop)
        keyring = patch.object(app.keyring, "get_password", blocked)
        keyring.start()
        self.addCleanup(keyring.stop)

    def client(self, answers, token=TOKEN):
        net = FakeNet(answers)
        patcher = patch.object(app.requests.adapters.HTTPAdapter, "send", lambda adapter, request, **kw: net(request))
        patcher.start()
        self.addCleanup(patcher.stop)
        return tumonline.TumOnline(lambda: token), net

    # ---- allow-list

    def test_only_read_endpoints_on_campus_tum_de_pass(self):
        ok = API + "noten?pToken=x"
        self.assertEqual(tumonline.validated_url(ok), ok)
        for url in (API + "terminCreate?pToken=x", API + "terminDelete", API + "requestToken",
                    API + "secretUpload", "http://campus.tum.de/tumonline/wbservicesbasic.noten",
                    "https://evil.example/tumonline/wbservicesbasic.noten",
                    "https://campus.tum.de:8443/tumonline/wbservicesbasic.noten",
                    "https://u:p@campus.tum.de/tumonline/wbservicesbasic.noten",
                    "https://campus.tum.de/tumonline/ee/rest/auth/token/refresh",
                    "https://campus.tum.de/tumonline/wbservicesbasic.notenX"):
            with self.subTest(url=url), self.assertRaises(tumonline.TumOnlineError) as caught:
                tumonline.validated_url(url)
            self.assertNotIn("evil", str(caught.exception))

    def test_session_refuses_disallowed_endpoint_before_any_network(self):
        session = tumonline.TumOnlineSession()
        with self.assertRaises(tumonline.TumOnlineError):
            session.get(API + "terminCreate?pTitel=x")

    def test_redirects_are_not_followed(self):
        moved = response(API + "noten", "", status=302,
                         headers={"Location": "https://evil.example/", "Content-Type": "text/html"})
        client, net = self.client({"noten": moved})
        with self.assertRaises(tumonline.TumOnlineError):
            client.grades()
        self.assertEqual(len(net.urls), 1)

    # ---- parsing

    def test_calendar_fields_window_and_links(self):
        client, net = self.client({"kalender": CALENDAR})
        with patch.object(tumonline, "datetime", wraps=datetime) as fake:
            fake.now.return_value = datetime(2026, 11, 28, 12, 0)
            result = client.calendar(7, 120)
        self.assertEqual(parse_qs(urlsplit(net.urls[0]).query)["pToken"], [TOKEN])
        self.assertEqual(result["total_in_feed"], 3)
        self.assertEqual([e["id"] for e in result["events"]], ["1", "2"])
        lecture, exam = result["events"]
        self.assertTrue(lecture["cancelled"])
        self.assertIsNone(lecture["url"])  # a link carrying pToken is dropped
        self.assertEqual(exam["locations"], ["Hörsaal 1", "Hörsaal 2"])
        self.assertEqual(exam["start"], "2027-02-10 10:00:00")
        self.assertFalse(exam["cancelled"])
        self.assertEqual((exam["module_code"], exam["appointment_type"], exam["exam"]),
                         ("INHN9999", "Prüfungstermin", True))
        self.assertEqual((lecture["module_code"], lecture["appointment_type"], lecture["exam"]),
                         (None, "Abhaltung", False))
        self.assertTrue(exam["url"].startswith("https://campus.tum.de/"))
        events = tumonline.parse_calendar(tumonline.parse_xml(CALENDAR))
        self.assertIsNone(events[0]["url"])  # off-site link dropped
        self.assertEqual(tumonline.parse_calendar(tumonline.parse_xml("<events/>")), [])

    def test_calendar_search_and_bounds(self):
        events = tumonline.parse_calendar(tumonline.parse_xml(CALENDAR))
        now = datetime(2026, 11, 28)
        self.assertEqual([e["id"] for e in tumonline.in_window(events, 0, 400, "inhn9999", now)], ["2"])
        self.assertEqual(tumonline.in_window(events, 0, 1, "", now), [])
        client, _ = self.client({"kalender": CALENDAR})
        self.assertEqual(client.calendar(-5, 10_000)["days_after"], 400)

    def test_grades_newest_first_without_personal_identifiers(self):
        client, _ = self.client({"noten": GRADES})
        grades = client.grades()
        self.assertEqual([g["grade"] for g in grades], ["B", "1,7"])
        self.assertEqual(grades[1]["title"], "Fiktive Grundlagen")
        self.assertIsNone(grades[0]["examiner"])
        self.assertEqual(grades[1]["credits"], "5")
        text = repr(grades)
        self.assertNotIn("12345678", text)
        self.assertNotIn("9999 99 999", text)
        self.assertNotIn("777", text)

    def test_courses(self):
        client, _ = self.client({"veranstaltungenEigene": LECTURES})
        (course,) = client.courses()
        self.assertEqual((course["id"], course["type_short"], course["semester_id"]), ("950001", "VO", "26W"))

    def test_error_messages(self):
        cases = {"Token ist nicht bestätigt!": tumonline.TokenNotConfirmed,
                 "Token ist ungültig!": tumonline.NoToken,
                 "Keine Rechte für Funktion wbservicesbasic.noten": tumonline.NoPermission}
        for message, kind in cases.items():
            client, _ = self.client({"noten": error(message)})
            with self.subTest(message=message), self.assertRaises(kind):
                client.grades()
        exc = tumonline.error_from_message(f"Unbekannt {TOKEN}")
        self.assertNotIn(TOKEN, str(exc))

    def test_unsafe_or_broken_xml(self):
        for body in ('<!DOCTYPE x [<!ENTITY a "b">]><events/>', "not xml", "<events><event>"):
            with self.subTest(body=body[:12]), self.assertRaises(tumonline.TumOnlineError):
                tumonline.parse_xml(body)
        with self.assertRaises(tumonline.TumOnlineError):
            tumonline.parse_confirmed(tumonline.parse_xml("<confirmed>maybe</confirmed>"))

    def test_http_failures_and_size_limit(self):
        client, _ = self.client({"noten": response(API + "noten", "x", status=503)})
        with self.assertRaises(tumonline.TumOnlineError):
            client.grades()
        with patch.object(tumonline, "MAX_RESPONSE_BYTES", 100):
            client, _ = self.client({"noten": GRADES})
            with self.assertRaises(tumonline.TumOnlineError):
                client.grades()

    # ---- token

    def test_missing_token_sends_nothing(self):
        client, net = self.client({}, token=None)
        with self.assertRaises(tumonline.NoToken):
            client.grades()
        self.assertEqual(net.urls, [])

    def test_token_confirmation(self):
        client, _ = self.client({"isTokenConfirmed": "<confirmed>true</confirmed>"})
        self.assertTrue(client.token_confirmed())
        client, _ = self.client({"isTokenConfirmed": "<confirmed>false</confirmed>"})
        self.assertFalse(client.token_confirmed())

    def test_request_token_is_only_allowed_inside_setup(self):
        client, net = self.client({"requestToken": f"<token>{TOKEN}</token>"}, token=None)
        with self.assertRaises(tumonline.TumOnlineError):
            client.request_token("not an id")
        self.assertEqual(net.urls, [])
        self.assertEqual(client.request_token("ab12cde"), TOKEN)
        query = parse_qs(urlsplit(net.urls[0]).query)
        self.assertEqual(query["pTokenName"], [tumonline.TOKEN_NAME])
        self.assertNotIn("pToken", query)
        self.assertEqual(client.session.allowed_endpoints, tumonline.READ_ENDPOINTS)
        with self.assertRaises(tumonline.TumOnlineError):
            client.session.get(API + "requestToken?pUsername=ab12cde")
        bad, _ = self.client({"requestToken": "<token>short</token>"}, token=None)
        with self.assertRaises(tumonline.TumOnlineError):
            bad.request_token("ab12cde")

    def test_tool_errors_hide_the_token(self):
        server = app.TumMcpServer()
        server._tumonline, _ = self.client({})
        server._tumonline._token = TOKEN

        def failing():
            raise RuntimeError(f"boom {API}noten?pToken={TOKEN}&x=1 and pToken={TOKEN[:-1]}Z")

        with patch.object(server._tumonline, "grades", failing):
            result = server.tool_functions()["tumonline_grades"]()
        self.assertIn("error", result)
        self.assertNotIn(TOKEN, result["error"])
        self.assertNotIn(TOKEN[:-1] + "Z", result["error"])
        self.assertIn(TOKEN, server._secrets())

    def test_read_only_tools_include_tumonline_views(self):
        for name in ("tumonline_calendar", "tumonline_courses", "tumonline_grades"):
            self.assertIn(name, app.READ_ONLY_TOOLS)


if __name__ == "__main__":
    unittest.main()
