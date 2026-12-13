"""Decide whether a job is worth Abi's time. Each check returns a reason when it says no,
so a run can show exactly why jobs were dropped and the rules can be tuned."""
import re
import unicodedata
from datetime import datetime, timedelta, timezone


MAX_AGE_HOURS = 24
MAX_YEARS = 2  # Abi, 2026-12-12: 0-2 years is fine (professional or not); 3+ is out

# ── TITLE ──
TITLE_WANT = re.compile(
    r"software|\bswe\b|\bsde\b|developer|(back|front|full)[- ]?(end|stack)\s*(software\s*)?(engineer|developer|dev\b)|"
    r"machine learning|\bml\b|\bai\b|\bllm|deep learning|applied scientist|"
    r"forward[- ]deployed|web engineer|mobile engineer|ios engineer|android engineer",
    re.I,
)
TITLE_SKIP = re.compile(
    r"senior|\bsr\.?\b|staff|principal|\blead\b|manager|director|head of|architect|\bvp\b|"
    r"president|intern\b|internship|co-?op|apprentice|\b(ii|iii|iv|v)\b|\b[2-5]\b|\bl[4-9]\b|\be[4-9]\b|"
    r"business develop|sales|solutions? (engineer|consultant)|support engineer|recruit|"
    r"hardware|firmware|embedded|asic|fpga|rtl|silicon|verification|mechanical|electrical|"
    r"\brf\b|analog|manufacturing|technician|clearance|instructor|teacher|tutor|"
    r"contract|freelance|part[- ]time|marketing|designer|writer|counsel|attorney|"
    r"supervisor|leader|postdoc|post-doc|ph\.?d|fellow\b|trainer|analyst|laborer|operator|"
    r"industrial|process engineer|environmental|chemical|civil|test engineer|summer|student|"
    r"\b(s|l|p)?mts\b|member of technical staff|researcher|research scientist|professor|"
    r"neuro|clinical|nurse|financial|accountant|technical writer|\bhubspot|salesforce developer|"
    r"coordinator|key holder|cashier|retail|\bstore\b|\bts\b|mid[- ]?level|expert|devops|"
    r"tester|\bqa\b|quality assurance|\bemb\b|\bcno\b|power platform|consultant|customer success|"
    r"identity and access|\biam\b|\bgame|\bvr\b|\bar/vr\b|\bxr\b|quantitative|\bquant\b|trading|security|diagnostic|controls engineer|"
    r"\b20(2[8-9]|3\d)\b",
    re.I,
)


# The title has to name an engineering job, not just mention AI or software.
TITLE_ROLE = re.compile(r"engineer|developer|programmer|scientist|\bswe\b|\bsde\b|\bcoder\b", re.I)
# Seniority words in other languages ("Ingénieur IA Sénior", "confirmé(e)").
TITLE_SKIP_OTHER = re.compile(r"confirme|experimente|erfahren|\bsenior\b|\bsenor\b|\bpleno\b", re.I)


def plain(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def check_title(title):
    title = plain(title)
    hit = TITLE_SKIP.search(title) or TITLE_SKIP_OTHER.search(title)
    if hit:
        return f"title: {hit.group(0).strip()}"
    if not TITLE_WANT.search(title):
        return "title: not a target role"
    if not TITLE_ROLE.search(title):
        return "title: not an engineering role"
    return None


# ── LOCATION (US only) ──
US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM "
    "NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()
US_WORDS = re.compile(
    r"united states|\busa\b|\bu\.s\.|\bus\b|\bamerica|new york|nyc|san francisco|bay area|seattle|"
    r"boston|austin|chicago|los angeles|denver|atlanta|dallas|houston|miami|san jose|palo alto|"
    r"mountain view|sunnyvale|menlo park|redmond|bellevue|cambridge, ma|washington|philadelphia|"
    r"pittsburgh|portland|salt lake|phoenix|san diego|raleigh|durham|nashville|minneapolis|detroit|"
    r"columbus|charlotte|irvine|santa clara|oakland|brooklyn|boulder|jersey city|hoboken|"
    r"california|texas|florida|illinois|massachusetts|colorado|georgia|virginia|oregon|arizona|"
    r"north carolina|ohio|michigan|minnesota|utah|tennessee|pennsylvania|new jersey|maryland",
    re.I,
)
NON_US = re.compile(
    r"canada|toronto|vancouver|montreal|ontario|united kingdom|\buk\b|london|england|scotland|"
    r"ireland|dublin|india|bangalore|bengaluru|hyderabad|pune|chennai|mumbai|delhi|gurgaon|noida|"
    r"germany|berlin|munich|france|paris|netherlands|amsterdam|spain|madrid|barcelona|portugal|"
    r"lisbon|poland|warsaw|krakow|israel|tel aviv|singapore|japan|tokyo|australia|sydney|melbourne|"
    r"brazil|s[aã]o paulo|mexico|argentina|buenos aires|colombia|bogot|chile|peru|costa rica|"
    r"philippines|manila|china|beijing|shanghai|shenzhen|hong kong|taiwan|taipei|korea|seoul|"
    r"vietnam|malaysia|indonesia|thailand|emea|apac|latam|europe|romania|ukraine|sweden|stockholm|"
    r"switzerland|zurich|denmark|copenhagen|italy|milan|czech|prague|belgium|austria|vienna|norway|"
    r"finland|hungary|serbia|greece|turkey|istanbul|uae|dubai|egypt|nigeria|kenya|south africa|"
    r"new zealand|estonia|lithuania|latvia|bulgaria|croatia|pakistan|bangladesh|sri lanka|"
    r"morocco|maroc|rabat|casablanca|tunisia|tunisie|tunis\b|algeria|saudi|riyadh|qatar|doha|ghana|"
    r"ethiopia|jordan|lebanon|cyprus|luxembourg|slovakia|slovenia|iceland|uruguay|ecuador|guatemala|"
    r"panama|dominican|puerto rico|nepal|cambodia|kazakhstan|armenia|georgia, tbilisi|\(abroad\)",
    re.I,
)
STATE_ABBR = re.compile(r"(?:,|\b-)\s*(" + "|".join(US_STATES) + r")\b")


def is_us(location):
    loc = location or ""
    if not loc.strip():
        return True  # unknown: keep rather than lose a real job
    if US_WORDS.search(loc):
        return True
    if NON_US.search(loc):
        return False
    if STATE_ABBR.search(loc):
        return True
    return bool(re.search(r"remote|anywhere|hybrid", loc, re.I))


# ── YEARS OF EXPERIENCE ──
YEARS = re.compile(
    r"\(?(\d{1,2})\s*\+?\s*(?:(?:-|–|to|or more)\s*\d{0,2}\s*\+?\s*)?\)?\s*years?(?:'|’)?\b[^.\n]{0,80}?\b"
    r"(experience|exp\b|industry|professional|working|software|engineering|development)",
    re.I,
)


# "...even if you don't meet all of the preferred qualifications" is not the section heading.
PREFERRED_SECTION = re.compile(r"(?<!the )preferred qualifications|preferred skills|nice[- ]to[- ]haves?|bonus points|pluses:", re.I)
PLUS_YEARS = re.compile(r"(\d{1,2})\s*\+\s*years?\b", re.I)
# A bullet that starts with the number: "3–7 years in one of the following: ..."
LEAD_YEARS = re.compile(r"^[\s\-•·*]*(?:at least |minimum (?:of )?)?(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?years?\b(?!\s+(old|ago))", re.I)
WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
NOT_A_REQUIREMENT = re.compile(
    r"holiday|per (calendar )?year|rotation|founded|history|innovat|in business|\bago\b|"
    r"we'?ve been|we have been|for (more|over) than|more than \d+ years|over \d+ years|company|every \d+ years|thereafter",
    re.I,
)


def _words_to_digits(text):
    # "three (3) years" -> "3 years", "four to six years" -> "4 to 6 years"
    text = re.sub(r"\b(" + "|".join(WORD_NUMS) + r")\s*\((\d+)\)", r"\2", text, flags=re.I)
    return re.sub(r"\b(" + "|".join(WORD_NUMS) + r")\b(?=\s*(\+|-|–|to|or)?\s*(\w+\s+)?years?)",
                  lambda m: str(WORD_NUMS[m.group(1).lower()]), text, flags=re.I)


# Experience that has to come from a real job, not internships or projects.
PROFESSIONAL = re.compile(
    r"professional|industry|full[- ]time|post[- ]?grad|after graduat|non[- ]?internship|commercial|"
    r"(excluding|not including|does not include|other than) internships?|internships? (do not|don'?t|will not|won'?t) count|"
    r"\bpaid\b|work(ing)? experience|in a production",
    re.I,
)
COUNTS_INTERNSHIPS = re.compile(r"including (relevant )?internships?|internships?,? (research|projects|or)|through internships?", re.I)


def years_required(text):
    """The main years-of-experience requirement, read the way Abi (with a Master's) would."""
    return experience_needed(text)[0]


def preferred_years(text):
    """Most years asked for as a 'preferred' / nice-to-have (ignored for new grad titles)."""
    text = _words_to_digits(text or "")
    parts = PREFERRED_SECTION.split(text)
    wished = parts[1:] + [s for s in re.split(r"(?<=[.;!?])\s+|\n+", parts[0])
                          if re.search(r"\bpreferred\b|nice to have|\bbonus\b|\ba plus\b|\bis an? (big )?plus\b|\bideally\b|\bpreferably\b", s, re.I)]
    best = 0
    for chunk in wished:
        for sentence in re.split(r"(?<=[.;!?])\s+|\n+", chunk):
            for m in list(YEARS.finditer(sentence)) + list(PLUS_YEARS.finditer(sentence)) + list(LEAD_YEARS.finditer(sentence)):
                n = int(m.group(1))
                window = sentence[max(0, m.start() - 40): m.end() + 40]
                # "3-4+ years of healthcare experience" is a domain wish, not software level.
                if 0 < n <= 15 and not NOT_A_REQUIREMENT.search(window) and not re.search(r"healthcare|clinical|domain|industry knowledge of", window, re.I):
                    best = max(best, n)
    return best


def experience_needed(text):
    """(most years asked for, the most *professional* years asked for)."""
    found, professional = [], []
    # Only the must-haves count: stop at the "preferred / nice to have" section.
    required = PREFERRED_SECTION.split(_words_to_digits(text or ""))[0]
    for sentence in re.split(r"(?<=[.;!?])\s+|\n+", required):
        if re.search(r"\bpreferred\b|nice to have|\bbonus\b|\ba plus\b|\bis an? (big )?plus\b", sentence, re.I):
            continue
        # "Ideally / preferably 3+ years" is optional, but "5+ years, ideally in a startup" is not:
        # only the part of the sentence after "ideally" is the wish.
        soft = re.search(r"\b(ideally|preferably|prefer)\b", sentence, re.I)
        if soft:
            sentence = sentence[:soft.start()]
        # "5+ years supporting X" / "3-7 years in banking" is a requirement even without the word "experience".
        matches = [m for m in list(YEARS.finditer(sentence)) + list(PLUS_YEARS.finditer(sentence))
                   + list(LEAD_YEARS.finditer(sentence)) if 0 < int(m.group(1)) <= 15]
        if not matches:
            continue
        # "Bachelor's with 3+ years, or Master's with 2+ years": the Master's number applies.
        master = re.search(r"master'?s?", sentence, re.I)
        if master and re.search(r"bachelor|\bbs\b|\bba\b", sentence, re.I):
            after = [m for m in matches if m.start() > master.start()]
            if after:
                found.append(int(after[0].group(1)))
                if PROFESSIONAL.search(sentence) and not COUNTS_INTERNSHIPS.search(sentence):
                    professional.append(found[-1])
                continue
        for m in matches:
            window = sentence[max(0, m.start() - 40): m.end() + 40]
            if NOT_A_REQUIREMENT.search(window):
                continue
            # "Bachelor's degree, OR 3+ years of experience": the degree alone is enough.
            if re.search(r"(degree|bachelor'?s?)[^.]{0,40}\bor\b\s*$", sentence[:m.start()], re.I):
                continue
            found.append(int(m.group(1)))
            if PROFESSIONAL.search(sentence) and not COUNTS_INTERNSHIPS.search(sentence):
                professional.append(found[-1])
    return (max(found) if found else None), (max(professional) if professional else None)


# Signs of an experienced hire even when no number of years is given.
SENIOR_IN_TEXT = re.compile(
    r"(seeking|looking for|hiring|searching for)\s+(a|an)\s+[^.\n]{0,50}?\b(senior|staff|principal|lead|mid[- ]level|experienced|seasoned)\b|"
    r"(proven|demonstrated) track record|extensive (professional |industry |hands-on )?experience|\bseasoned\b|"
    r"deep expertise|significant (professional |industry )?experience|"
    # Experience described in words: "you've shipped ML features to production and owned them",
    # "you operate production EKS services confidently", "track record of ...".
    r"you'?ve (built|shipped|written|designed|owned|operated|scaled|led|deployed|run)\b[^.\n]{0,90}\b(production|at scale|after launch|in the wild)|"
    r"you('re| are)? (design and ship|operate|own|run)\b[^.\n]{0,60}\bproduction|"
    r"production[^.\n]{0,40}\bconfidently|\btrack record of",
    re.I,
)

# Base pay that starts this high is almost always for experienced hires.
SALARY = re.compile(r"\$\s?(\d{2,3}),?(\d{3})\b|\$\s?(\d{2,3})\s?k\b", re.I)
HIGH_PAY_FLOOR = 180_000


def pay_floor(text):
    """Lowest base salary mentioned in a pay range, or None."""
    for m in SALARY.finditer(text or ""):
        after = text[m.end(): m.end() + 30]
        if not re.match(r"\s*(-|–|to)\s*\$?\s?\d", after):
            continue  # only the start of a range like "$180,000 - $250,000"
        n = int(m.group(1) + m.group(2)) if m.group(1) else int(m.group(3)) * 1000
        if 30_000 <= n <= 1_000_000:
            return n
    return None


# ── GRADUATION YEAR (Abi finished her M.S. in May 2026) ──
GRADUATED = (2026, 6)
MONTHS = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}
GRAD_WINDOW = re.compile(
    r"graduat\w*\s+(?:between|from|in|during)\s+(?:the\s+)?(?:(?P<mon>[a-z]{3})[a-z]*\.?\s+|(?:spring|summer|fall|winter)\s+)?(?P<year>20\d\d)",
    re.I,
)
STILL_STUDENT = re.compile(r"(must be|currently|actively) (pursuing|enrolled)|enrolled in an? [^.\n]{0,30}(degree|program)|returning to school", re.I)
RECENT_GRAD_OK = re.compile(r"recent(ly)? grad|graduated (within|in the (last|past))|or (have )?graduated", re.I)


def grad_year_block(text):
    """Roles only for students still in school, or for a later graduating class."""
    if RECENT_GRAD_OK.search(text or ""):
        return None
    for m in GRAD_WINDOW.finditer(text or ""):
        mon = MONTHS.get((m.group("mon") or "").lower()[:3], 1)
        if (int(m.group("year")), mon) > GRADUATED:
            return f"for students graduating {m.group(0).split(None, 1)[1]} (you graduated May 2026)"
    for s in sentences(text):
        if STILL_STUDENT.search(s) and not re.search(r"\bor\b[^.\n]{0,40}(degree|graduat)", s, re.I):
            return "only for current students"
    return None
NEGATED = re.compile(r"^[^.\n]{0,60}\b(not|isn'?t|aren'?t)\s+(required|necessary|expected|needed|a must)", re.I)


def asks_for_experienced(text):
    # "Deep expertise ... is not required" is the opposite of asking for it.
    text = text or ""
    for m in SENIOR_IN_TEXT.finditer(text):
        if NEGATED.search(text[m.end():]):
            continue
        # "You've built an app during school / in an internship" is fine for a new grad.
        start = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
        end = min([i for i in (text.find(".", m.end()), text.find("\n", m.end())) if i >= 0] or [len(text)])
        if SCHOOL_WORK.search(text[start:end]):
            continue
        return True
    return False


SCHOOL_WORK = re.compile(r"school|coursework|class project|personal project|side project|internship|research|hackathon|university|academic", re.I)


EARLY_TITLE = re.compile(r"new grad|graduate|early career|entry|junior|\bjr\b|associate|\b(i|1)\b|university|campus", re.I)


# ── SPONSORSHIP ──
NO_SPONSOR = re.compile(
    r"(not|unable to|cannot|can ?not|won'?t|will not|do not|does not|don'?t|no longer)\s+(be\s+)?(able\s+to\s+)?"
    r"(offer\s+|provide\s+|support\s+)?(visa\s+|immigration\s+|employment\s+|h-?1b\s+)?sponsor|"
    r"no\s+(visa\s+|immigration\s+)?sponsorship|sponsorship\s+(is\s+)?not\s+(available|offered|provided)|"
    r"without\s+(the\s+need\s+for\s+|requiring\s+|needing\s+)?(current\s+or\s+future\s+|future\s+)?(visa\s+)?sponsorship|"
    r"u\.?s\.? citizen(ship)?\s+(is\s+)?(required|only)|must\s+be\s+(a\s+)?u\.?s\.?\s+citizen|"
    r"security clearance|secret clearance|ts/sci|\bitar\b|green card holders? only|"
    r"(citizens?|permanent residents?) only",
    re.I,
)
YES_SPONSOR = re.compile(
    r"(visa|h-?1b|immigration) sponsorship (is\s+)?(available|offered|provided)|"
    r"(will|can|able to|happy to|we) sponsor|sponsorship (is\s+)?available|open to sponsor",
    re.I,
)


# "Visa Sponsorship through PayPal is not available", "will not consider candidates who require
# sponsorship": any sentence about sponsorship with a no in it, unless it's a yes or a maybe.
NEGATIVE = re.compile(r"\b(not|no|unable|cannot|can'?t|won'?t|without|ineligible|never)\b|n'?t\b", re.I)
NOT_A_NO = re.compile(r"not guaranteed|whether or not|regardless|no matter|not required to disclose", re.I)


def sentences(text):
    # "U.S. citizen" must not be cut into two sentences at "U.S."
    text = re.sub(r"\bU\.S\.(A\.)?", "US", text or "", flags=re.I)
    return re.split(r"(?<=[.;!?])\s+|\n+|\s+[-•·]\s+", text)


def sponsorship(text):
    if NO_SPONSOR.search(text or ""):
        return "no"
    yes = False
    for s in sentences(text):
        if not re.search(r"sponsor", s, re.I):
            continue
        if YES_SPONSOR.search(s):
            yes = True
        elif NEGATIVE.search(s) and not NOT_A_NO.search(s):
            return "no"
    return "yes" if yes else "unknown"


CLEARANCE = re.compile(
    r"(security|secret|top[- ]secret|\bts\b|dod|government|federal|customer|public trust|active|interim)\s+(security\s+)?clearance|"
    r"(obtain|maintain|hold|possess|eligib\w*)\s+(for\s+)?(an?\s+|the\s+)?(\w+\s+){0,3}clearance|"
    r"clearance\s+(is\s+|will be\s+)?required|ts/sci|public trust|polygraph",
    re.I,
)
NO_CLEARANCE = re.compile(r"no (security )?clearance|clearance (is )?not (required|needed)|not require (a )?(security )?clearance", re.I)
CITIZEN = re.compile(r"u\.?s\.? citizen|united states citizen|\bu\.?s\.? persons?\b|green card|permanent residen|\bitar\b|export control", re.I)
REQUIRED = re.compile(r"\bmust\b|requir|\bonly\b|eligib|\bneed|necessary|condition of|limited to|restricted to", re.I)
EEO = re.compile(r"regardless of|without regard|discriminat|citizenship status|equal (employment )?opportunity", re.I)


def work_permit_block(text):
    """Why Abi can't take the job even if they sponsor: clearance or citizens / green card only."""
    for s in sentences(text):
        if CLEARANCE.search(s) and not NO_CLEARANCE.search(s):
            return "needs a security clearance"
        if CITIZEN.search(s) and REQUIRED.search(s) and not EEO.search(s):
            return "US citizens / green card holders only"
    return None


# ── STAFFING / FAKE POSTERS ──
BLOCKED_COMPANIES = re.compile(
    r"beacon ?fire|synergistic ?it|revature|smart ?it ?frame|fdm group|skill ?storm|genspark|"
    r"collabera|infosys|cognizant|tata consultancy|\btcs\b|wipro|\bhcl\b|tech ?mahindra|capgemini|"
    r"mindtree|ltimindtree|mphasis|accenture federal|jobot|\bdice\b|cybercoders|robert half|"
    r"teksystems|insight global|randstad|kforce|apex systems|staffing|recruiting|talent solutions|"
    r"consultancy|consulting services|it services|infotech|software solutions|tech solutions llc|\btalent|"
    r"weekday ai|\bweekday\b",
    re.I,
)
STAFFING_TEXT = re.compile(
    r"\bc2c\b|corp[- ]to[- ]corp|\bw2 only\b|on behalf of (our|a) client|our client is|"
    r"third[- ]party (vendor|recruit)|training and placement|marketing your (profile|resume)",
    re.I,
)


# Defense and government contractors almost always need US citizenship or a clearance,
# even when the short list entry doesn't say so.
CITIZEN_ONLY_COMPANIES = re.compile(
    r"lockheed|northrop|raytheon|\brtx\b|l3harris|general dynamics|\bgdms\b|bae systems|leidos|\bsaic\b|"
    r"booz allen|\bcaci\b|peraton|parsons|\bsmx\b|anduril|spacex|naval nuclear|mantech|\bmitre\b|"
    r"sandia|los alamos|lawrence livermore|huntington ingalls|keylogic|american systems|b/core|"
    r"wyetech|woodsong|altron|ita international|bluestaq|noblis|\bgdit\b|textron|sierra nevada|"
    r"shield ai|^shield$|belay tech|swift group|rei systems|palantir usg|jacobs|amentum|\bkbr\b|\bv2x\b|chenega|\bicf\b|aerovironment|\bav\b",
    re.I,
)


def check_fake(company, text):
    if BLOCKED_COMPANIES.search(company):
        return "staffing/consultancy company"
    if STAFFING_TEXT.search(text or ""):
        return "staffing language in description"
    return None


# ── ALL TOGETHER ──
def evaluate(j, now=None):
    """Returns (keep, reason). Fills j['years'] and j['sponsorship'] for the dashboard."""
    now = now or datetime.now(timezone.utc)
    j["years"], j["sponsorship"] = None, "unknown"

    # Only when there's no date at all (iCIMS) or Workday's vague "Posted Yesterday" do we
    # fall back to when we first saw the job, and never on a board's very first check.
    # A clear old date always wins.
    fresh = timedelta(hours=MAX_AGE_HOURS)
    age = now - datetime.fromisoformat(j["posted_at"]) if j.get("posted_at") else None
    posted_ok = age is not None and age <= fresh
    vague = age is None or (j["ats"] in ("workday", "workday_site") and age <= timedelta(hours=48))
    seen_ok = vague and not j.get("baseline") and now - datetime.fromisoformat(j["first_seen"]) <= fresh
    if not (posted_ok or seen_ok):
        return False, "older than 24h" if j.get("posted_at") else "no date (first check)"

    return content_ok(j)


def experienced_hire(text):
    """For titles that don't say new grad / junior: signs they really want experience."""
    wish = preferred_years(text)
    if wish >= 3:
        return f"prefers {wish}+ years (title isn't new grad / junior)"
    if asks_for_experienced(text):
        return "description asks for an experienced hire"
    floor = pay_floor(text)
    if floor and floor >= HIGH_PAY_FLOOR:
        return f"pay starts at ${floor // 1000}k (experienced-hire range)"
    return None


def content_ok(j):
    """Every check except the date: title, place, real company, sponsorship, level."""
    text = f"{j['title']}\n{j['description']}"
    early = EARLY_TITLE.search(j["title"])
    j["years"], pro_years = experience_needed(j["description"])
    j["sponsorship"] = sponsorship(text)
    reason = (
        check_title(j["title"])
        or (None if is_us(j["location"]) else "not in the US")
        or check_fake(j["company"], text)
        or ("defense company (usually US citizens only)" if CITIZEN_ONLY_COMPANIES.search(j["company"]) else None)
        or work_permit_block(text)
        or ("says no sponsorship" if j["sponsorship"] == "no" else None)
        or (f"needs {j['years']}+ years" if j["years"] and j["years"] > MAX_YEARS else None)
        or (f"needs {pro_years}+ years of professional experience" if pro_years and pro_years > MAX_YEARS else None)
        or grad_year_block(j["description"])
        or (None if early else experienced_hire(j["description"]))
    )
    return (reason is None), reason
