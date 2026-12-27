"""What is written and said in the example project (`example.py`): nothing here comes from a model."""

from __future__ import annotations

from typing import Any, NamedTuple

EXAMPLE_BINARY = "example"  # an executor of type `mock` with this `binary` works on the example's tasks only
CHECK = {"name": "tests", "cmd": "python -m unittest -q", "required": True, "timeout_sec": 120}


class Part(NamedTuple):
    key: str
    after: tuple[str, ...]
    files: dict[str, str]  # as they are right
    first_try: dict[str, str]  # what the first round writes instead: the tests find the mistake


BILL = '''"""Who pays how much. All amounts are in cents."""


def split(total: int, people: int) -> list[int]:
{body}
'''
TEST_BILL = '''import unittest

from bill import split


class SplitTest(unittest.TestCase):
    def test_even(self):
        self.assertEqual(split(9000, 3), [3000, 3000, 3000])
{more}

if __name__ == "__main__":
    unittest.main()
'''
NOTHING_LOST = '''
    def test_no_cent_is_lost(self):
        for people in range(1, 8):
            self.assertEqual(sum(split(10000, people)), 10000)

    def test_shares_differ_by_a_cent_at_most(self):
        shares = split(10000, 7)
        self.assertLessEqual(max(shares) - min(shares), 1)
'''
START = {
    "bill.py": BILL.format(body="    return [total // people] * people"),
    "test_bill.py": TEST_BILL.format(more=""),
    ".gitignore": "__pycache__/\n",
}
PARTS = (
    Part("split", (), {
        "bill.py": BILL.format(body=(
            "    share, left = divmod(total, people)\n"
            "    return [share + 1] * left + [share] * (people - left)"
        )),
        "test_bill.py": TEST_BILL.format(more=NOTHING_LOST),
    }, {
        "bill.py": BILL.format(body="    return [round(total / people)] * people"),
        "test_bill.py": TEST_BILL.format(more=NOTHING_LOST),
    }),
    Part("tip", (), {
        "tip.py": '''def with_tip(total: int, percent: int) -> int:
    """The bill with a tip, in cents. Part of a cent is rounded up."""
    return total + -(-total * percent // 100)
''',
        "test_tip.py": '''import unittest

from tip import with_tip


class TipTest(unittest.TestCase):
    def test_ten_percent(self):
        self.assertEqual(with_tip(10000, 10), 11000)

    def test_part_of_a_cent(self):
        self.assertEqual(with_tip(101, 10), 112)


if __name__ == "__main__":
    unittest.main()
''',
    }, {}),
    Part("both", ("split", "tip"), {
        "main.py": '''"""python main.py 100 3 10: a bill of 100, three people, a tip of 10 percent."""

import sys

from bill import split
from tip import with_tip


def lines(total: float, people: int, percent: int) -> list[str]:
    cents = with_tip(round(total * 100), percent)
    return [f"{number}: {share / 100:.2f}" for number, share in enumerate(split(cents, people), 1)]


if __name__ == "__main__":
    print("\\n".join(lines(float(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]))))
''',
        "test_main.py": '''import unittest

from main import lines


class MainTest(unittest.TestCase):
    def test_three_people_and_a_tip(self):
        self.assertEqual(lines(100, 3, 10), ["1: 36.67", "2: 36.67", "3: 36.66"])


if __name__ == "__main__":
    unittest.main()
''',
    }, {}),
)

STORY: dict[str, dict[str, Any]] = {
    "zh": {
        "project": "示例：聚餐分账",
        "readme": "# 聚餐分账\n\n一个很小的示例项目：算出每个人付多少钱。\n",
        "planner": "示例规划者", "executor": "示例执行者",
        "asked": "三个人平分 100 元，加起来只有 99.99，少了一分钱。修好它。再支持加小费，最后要能在命令行里算。",
        "answer": (
            "这是示例：我说的话是事先写好的，不调用模型，也不花钱。下面的任务、检查和交付是真的在做。\n\n"
            "我把它分成三件事：\n1. 除不尽时，一分钱也不丢\n2. 加小费，和第 1 件同时做\n3. 命令行，等前两件做完再开始\n\n"
            "每件做完都会真的跑一遍测试，没过就退回去改。"
        ),
        "goal": "分账一分不差，能加小费，能在命令行里算",
        "tasks": {
            "split": ("除不尽时一分不丢", "split() 除不尽时会丢掉零头。把零头分给前面几个人，并补上测试。",
                      "各人的钱加起来等于总数，彼此最多差一分"),
            "tip": ("加上小费", "新增 with_tip()：按百分比加小费，不到一分的进一分，并写测试。", "100 元加 10% 是 110 元"),
            "both": ("在命令行里算", "新增 main.py：输入总额、人数和小费比例，输出每个人付多少。", "python main.py 100 3 10 输出三个人的金额"),
        },
        "said": {
            "split_first": "改成四舍五入，补了两个测试。",
            "split": "零头改成一人一分，分给前面几个人；两个新测试都有了。",
            "tip": "加了 with_tip()，不到一分的进一分，带两个测试。",
            "both": "加了 main.py，用的是前两件的 split() 和 with_tip()。",
        },
        "accepted": "检查都过了，改动和要求一致。",
        "done": (
            "三件都做完了，也合到了一起。第 1 件头一回没过检查：四舍五入还是会少一分钱，退回去改了才过。点开任务能看到经过。\n\n"
            "现在可以点「交付」，把结果写回示例文件夹。看够了，用上面的「移除示例」把它整个拿掉，再打开你自己的项目。"
        ),
        "stopped": "这个示例没有走完：有任务停下了。点开它能看到原因。也可以移除示例，再看一次。",
        "canned": "我只是示例里的规划者，只会事先写好的这几句，看不懂你说的话。想让真正的 Agent 干活，打开你自己的项目。",
        "unknown": "示例执行者只会做示例里的三件事，这一件它不会。",
        "looks": "看一下 {name}", "writes": "写 {name}",
    },
    "en": {
        "project": "Example: split a bill",
        "readme": "# Split a bill\n\nA very small example project: what does each person pay?\n",
        "planner": "Example orchestrator", "executor": "Example executor",
        "asked": "Splitting 100 among three people adds up to 99.99: a cent is lost. Fix that. Then add a tip, and let me use it from the command line.",
        "answer": (
            "This is an example: what I say was written beforehand. No model is called and it costs nothing. The tasks, the "
            "checks and the delivery below are real.\n\n"
            "I split it into three tasks:\n1. Lose no cent when it does not divide evenly\n2. Add a tip, at the same time as 1\n"
            "3. The command line, once both are done\n\n"
            "After each task the tests really run. If they fail, it goes back to be fixed."
        ),
        "goal": "Split a bill to the cent, with a tip, from the command line",
        "tasks": {
            "split": ("Lose no cent", "split() drops the remainder when the bill does not divide evenly. Share it among the first people and add tests.",
                      "The shares add up to the total and differ by a cent at most"),
            "tip": ("Add a tip", "Add with_tip(): a tip in percent, part of a cent rounded up, with tests.", "100 with 10% is 110"),
            "both": ("Use it from the command line", "Add main.py: takes the total, the people and the tip, prints what each person pays.",
                     "python main.py 100 3 10 prints three amounts"),
        },
        "said": {
            "split_first": "Rounded the shares and added two tests.",
            "split": "The remainder now goes to the first people, a cent each. Both new tests are there.",
            "tip": "Added with_tip(), which rounds part of a cent up, with two tests.",
            "both": "Added main.py on top of split() and with_tip().",
        },
        "accepted": "All checks passed and the change does what was asked.",
        "done": (
            "All three tasks are done and merged. The first one failed its check at first: rounding still loses a cent, so it "
            "went back and was fixed. Open the task to see how.\n\n"
            "Now you can press Deliver to write the result back to the example's folder. When you have seen enough, "
            "\u201cRemove the example\u201d above takes all of it away. Then open a project of your own."
        ),
        "stopped": "This example did not finish: a task stopped. Open it to see why, or remove the example and start it again.",
        "canned": "I am only the example's orchestrator. I know these few prepared sentences and cannot understand yours. For real agents, open a project of your own.",
        "unknown": "The example's executor only knows the example's three tasks, not this one.",
        "looks": "Reading {name}", "writes": "Writing {name}",
    },
}


def find_part(title: str) -> tuple[dict[str, Any], Part] | None:
    """The story and the part of it that a task with this title is."""
    return next((
        (story, part) for story in STORY.values() for part in PARTS if story["tasks"][part.key][0] == title
    ), None)
