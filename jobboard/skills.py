"""Skill vocabulary used for match scores, keyword gaps and tailoring checks."""
from __future__ import annotations

import re

# canonical name -> alternative spellings (regex fragments, case-insensitive)
VOCAB: dict[str, str] = {
    # embedded / hardware
    "Embedded": r"embedded( systems?| software| c)?", "Firmware": r"firmware", "RTOS": r"rtos|freertos|zephyr|real[- ]time operating systems?|threadx|vxworks|qnx",
    "Bare-Metal": r"bare[- ]metal", "STM32": r"stm32\w*", "ESP32": r"esp32\w*", "Arduino": r"arduino", "Raspberry Pi": r"raspberry pi",
    "Jetson": r"jetson", "ARM": r"arm( cortex)?([- ][amr]\d*)?|cortex[- ]m\d*", "Microcontrollers": r"micro-?controllers?|mcus?",
    "UART": r"uart|usart", "SPI": r"spi", "I2C": r"i2c|i²c", "CAN": r"can[- ]?(bus|fd)|canopen", "DMA": r"dma", "GPIO": r"gpios?", "USB": r"usb",
    "Ethernet": r"ethernet", "Device Drivers": r"device drivers?|driver development|linux drivers?", "Linux Kernel": r"linux kernel|kernel development|kernel modules?",
    "Yocto": r"yocto|buildroot", "Bootloader": r"boot ?loaders?|u-boot", "JTAG": r"jtag|swd", "Oscilloscope": r"oscilloscopes?", "Logic Analyzer": r"logic analy[sz]ers?",
    "PCB Design": r"pcbs?( design| layout)?|printed circuit boards?", "Altium": r"altium", "KiCad": r"kicad", "Schematics": r"schematics?( capture)?", "Soldering": r"solder(ing)?",
    "FPGA": r"fpgas?", "Verilog": r"verilog", "SystemVerilog": r"system ?verilog", "VHDL": r"vhdl", "RTL": r"rtl", "ASIC": r"asics?", "UVM": r"uvm", "Vivado": r"vivado",
    "Analog Design": r"analog( circuit)?( design)?", "Power Electronics": r"power electronics", "RF": r"rf|radio frequency", "Signal Integrity": r"signal integrity",
    "Cadence": r"cadence", "Synopsys": r"synopsys", "SPICE": r"(lt|p|h)?spice", "Hardware-in-the-Loop": r"hardware[- ]in[- ]the[- ]loop|hil( test\w*)?", "LabVIEW": r"labview",
    # robotics / controls / mechanical
    "Robotics": r"robot(s|ics?)?", "ROS": r"ros ?2?|robot operating system", "PID": r"pid", "Controls": r"control (systems?|theory|algorithms?)|controls( engineering)?",
    "Motor Control": r"motor control|foc", "Kinematics": r"kinematics?", "Dynamics": r"(vehicle|rigid[- ]body|multi-?body|robot|flight|fluid|structural) dynamics", "Motion Planning": r"(motion|path|trajectory) planning",
    "MPC": r"mpc|model predictive control", "SLAM": r"slam", "Localization": r"locali[sz]ation", "Odometry": r"odometry", "Sensor Fusion": r"sensor fusion|kalman( filter\w*)?|ekf",
    "Perception": r"perception", "LiDAR": r"lidar", "Computer Vision": r"computer vision|machine vision", "OpenCV": r"opencv", "Simulink": r"simulink", "MATLAB": r"matlab",
    "Gazebo": r"gazebo", "Isaac Sim": r"isaac( sim| gym| lab)?", "PLC": r"plcs?", "Mechatronics": r"mechatronics?", "SolidWorks": r"solidworks", "CAD": r"cad", "AutoCAD": r"autocad",
    "FEA": r"fea|finite element( analysis)?", "ANSYS": r"ansys", "GD&T": r"gd&(amp;)?t", "3D Printing": r"3d[- ]print(ing|ed)?", "CNC": r"cnc", "AprilTags": r"april ?tags?", "Foxglove": r"foxglove",
    "UAV": r"uavs?|drones?|quadcopters?", "Autonomy": r"autonom(y|ous( systems?| vehicles?)?)",
    # languages
    "C++": r"c\+\+(\d\d)?|c/c\+\+", "Python": r"python", "MicroPython": r"micropython", "Java": r"java", "JavaScript": r"javascript", "TypeScript": r"typescript",
    "C#": r"c#|c sharp", "Rust": r"rust", "Kotlin": r"kotlin", "Swift": r"swift", "Scala": r"scala", "Ruby": r"ruby( on rails)?", "PHP": r"php", "Dart": r"dart",
    "SQL": r"sql", "Bash": r"bash|shell script(s|ing)?", "Assembly": r"assembly language|assembler", "HTML/CSS": r"html5?|css3?", "Golang": r"golang",
    # software
    "React": r"react(\.?js)?", "React Native": r"react native", "Node.js": r"node(\.?js)", "Express": r"express\.?js", "Next.js": r"next\.?js", "Angular": r"angular", "Vue": r"vue(\.?js)?",
    "Django": r"django", "Flask": r"flask", "FastAPI": r"fastapi", "Spring": r"spring boot|spring framework", ".NET": r"\.net( core)?", "GraphQL": r"graphql", "REST APIs": r"rest(ful)?( apis?)",
    "gRPC": r"grpc", "Microservices": r"micro-?services", "Distributed Systems": r"distributed systems?", "AWS": r"aws|amazon web services", "GCP": r"gcp|google cloud( platform)?", "Azure": r"azure",
    "Docker": r"docker|containeri[sz]ation", "Kubernetes": r"kubernetes|k8s", "Terraform": r"terraform", "CI/CD": r"ci/?cd|continuous integration", "GitHub Actions": r"github actions", "Jenkins": r"jenkins",
    "Git": r"git", "Linux": r"linux|unix", "PostgreSQL": r"postgres(ql)?", "MySQL": r"mysql", "MongoDB": r"mongo(db)?", "Redis": r"redis", "Kafka": r"kafka", "Firebase": r"firebase", "Flutter": r"flutter",
    "Android": r"android", "iOS": r"ios", "Unit Testing": r"unit test(s|ing)?|googletest|gtest|pytest|junit", "CMake": r"cmake", "Algorithms": r"algorithms?", "Data Structures": r"data structures?",
    "OOP": r"object[- ]oriented( programming| design)?|oop", "Networking": r"tcp/ip|networking protocols?|computer networks?", "Multithreading": r"multi-?thread(ing|ed)|concurrency",
    # ml / data
    "Machine Learning": r"machine learning|ml", "Deep Learning": r"deep learning|neural networks?", "PyTorch": r"pytorch", "TensorFlow": r"tensorflow", "JAX": r"jax", "CUDA": r"cuda",
    "LLMs": r"llms?|large language models?|generative ai|genai", "NLP": r"nlp|natural language processing", "Reinforcement Learning": r"reinforcement learning", "scikit-learn": r"scikit[- ]learn|sklearn",
    "Pandas": r"pandas", "NumPy": r"numpy", "Matplotlib": r"matplotlib", "Spark": r"(apache |py)spark", "Airflow": r"airflow", "Snowflake": r"snowflake", "Databricks": r"databricks", "dbt": r"dbt",
    "ETL": r"etl|data pipelines?", "Tableau": r"tableau", "Power BI": r"power ?bi", "Looker": r"looker", "Statistics": r"statistics|statistical (analysis|model\w*)", "A/B Testing": r"a/b test(s|ing)?", "MediaPipe": r"mediapipe",
    "Data Analysis": r"data (analysis|analytics)", "YOLO": r"yolo\w*", "RealSense": r"realsense",
    # business
    "PowerPoint": r"power ?point", "Financial Modeling": r"financial model(s|ing|ling)?", "Valuation": r"valuations?|dcf", "Accounting": r"accounting|gaap|ifrs",
    "Financial Analysis": r"financial analysis|fp&(amp;)?a", "Market Research": r"market research|competitive analysis", "Marketing": r"marketing", "Digital Marketing": r"digital marketing|paid (media|social)|sem",
    "SEO": r"seo", "Google Analytics": r"google analytics|ga4", "Social Media": r"social media", "Content Creation": r"content (creation|marketing|writing)|copywriting", "CRM": r"crm", "Salesforce": r"salesforce",
    "HubSpot": r"hubspot", "Sales": r"business development|(inside|outbound|technical) sales|sales (operations|strategy|experience|pipeline|development|calls)", "Consulting": r"consulting", "Supply Chain": r"supply chain|logistics", "Procurement": r"procurement|sourcing", "Operations": r"operations management|process improvement|lean manufacturing|six sigma",
    "Project Management": r"project management", "Product Management": r"product management|product roadmaps?", "Agile": r"agile|scrum", "Jira": r"jira", "SAP": r"sap", "ERP": r"erp", "Figma": r"figma",
    "User Research": r"user research|usability testing", "Bloomberg": r"bloomberg( terminal)?", "Audit": r"audit(ing)?", "Tax": r"tax(ation)?", "Human Resources": r"human resources|talent acquisition", "VBA": r"vba",
    "Actuarial": r"actuar(ial|y)", "Risk Management": r"risk management", "Investment Banking": r"investment banking|m&(amp;)?a", "Private Equity": r"private equity|venture capital",
}
# Names that are ordinary words or letters: matched case-sensitively, in skill-like context.
_CASED = {
    "Excel": r"\bExcel\b(?!\s+(?:in|at|as)\b)|\bMS[ -]Excel\b",
    "C": r"(?<![\w+#&./-])C(?=\s*(?:,|/|\)|;|\band\b|\bor\b|\bprogramming\b|\blanguage\b|\.\s|$))(?!\+)",
    "Go": r"(?<![\w-])Go(?=\s*(?:,|/|\)|;|\bor\b|\bprogramming\b|\blanguage\b))",
    "R": r"(?<![\w&./-])R(?=\s*(?:,|/|\)|;|\bor\b|\bprogramming\b|\bstudio\b))(?!&)",
}


def _split_alts(rx: str) -> list[str]:
    out, depth, cur, i = [], 0, "", 0
    while i < len(rx):
        ch = rx[i]
        if ch == "\\":
            cur += rx[i:i + 2]; i += 2; continue
        depth += (ch == "(") - (ch == ")")
        if ch == "|" and depth == 0:
            out.append(cur); cur = ""
        else:
            cur += ch
        i += 1
    return out + [cur]


def _firsts(rx: str) -> set[str]:
    """Characters a match can start with, so each pattern is tried only where it could match."""
    out = set()
    for alt in _split_alts(rx):
        if alt.startswith("("):
            depth = 0
            for end, ch in enumerate(alt):
                depth += (ch == "(") - (ch == ")")
                if depth == 0:
                    break
            out |= _firsts(alt[1:end])
            if alt[end + 1:end + 2] == "?":
                out |= _firsts(alt[end + 2:])
        else:
            out.add(alt[1] if alt[0] == "\\" else alt[0])
    return out


_CASED_RX = {name: re.compile(rx) for name, rx in _CASED.items()}
_BY_FIRST: dict[str, list[tuple[str, re.Pattern]]] = {}
for _name, _rx in VOCAB.items():
    _p = re.compile(rf"(?:{_rx})(?![\w+#])")
    for _ch in _firsts(_rx):
        _BY_FIRST.setdefault(_ch, []).append((_name, _p))
_START = re.compile(r"(?<![\w+#.])[\w.]")
_IMPLIES = {"C++": [], "SystemVerilog": ["Verilog"], "MicroPython": ["Python"], "React Native": ["React"], "Golang": ["Go"], "Digital Marketing": ["Marketing"],
            "STM32": ["Microcontrollers", "Embedded", "ARM"], "ESP32": ["Microcontrollers", "Embedded"], "Firmware": ["Embedded"], "Bare-Metal": ["Embedded"],
            "ROS": ["Robotics"], "PID": ["Controls"], "OpenCV": ["Computer Vision"], "PyTorch": ["Deep Learning"], "TensorFlow": ["Deep Learning"],
            "PostgreSQL": ["SQL"], "MySQL": ["SQL"], "RTOS": ["Embedded"], "AutoCAD": ["CAD"], "SolidWorks": ["CAD"], "UAV": ["Robotics"]}


def find_skills(text: str) -> set[str]:
    """Skills literally present in the text."""
    text = text or ""
    low = text.lower()
    found = set()
    for m in _START.finditer(low):
        for name, rx in _BY_FIRST.get(m[0], ()):
            if name not in found and rx.match(low, m.start()):
                found.add(name)
    found |= {n for n, rx in _CASED_RX.items() if rx.search(text)}
    if re.search(r"(?<![\w])C/C\+\+", text):
        found |= {"C", "C++"}
    return found


def expand(skills: set[str]) -> set[str]:
    """Add skills that a listed one clearly implies (STM32 -> microcontrollers)."""
    out, todo = set(skills), list(skills)
    while todo:
        for s in _IMPLIES.get(todo.pop(), []):
            if s not in out:
                out.add(s); todo.append(s)
    return out
