import ast, asyncio, re, unittest
from collections import Counter, defaultdict
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def load_wordseek_functions():
    tree = ast.parse((ROOT / "wordseek.py").read_text(encoding="utf-8"))
    wanted = {"_button_text_rows","detect_word_length","_extract_status_tokens","extract_from_raw_bytes","solve_wordseek","get_matches_from_board","_signature","_wait_for_update"}
    nodes = [n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in wanted]
    ns = {"asyncio":asyncio,"re":re,"Counter":Counter,"defaultdict":defaultdict,
      "ALL_WORDS":{"CLANG","CLEAN","CRANE","PLANT","ALLOT","APPLE","BANAL","CANAL","CABAL","CIVIC","LEVEL","EERIE"},
      "_WORD_FREQUENCY":Counter("ETAOINSHRDLU"),"MIN_LENGTH":3,"MAX_LENGTH":7,
      "STATUS_GREEN":{"correct","match","green"},"STATUS_YELLOW":{"yellow","present","misplaced","wrong_position"},
      "STATUS_RED":{"absent","red","wrong","gray","grey"},
      "ALL_STATUSES":{"correct","match","green","yellow","present","misplaced","wrong_position","absent","red","wrong","gray","grey"},
      "WIN_KEYWORDS":("congrats","guessed the word","guessed it","game over","you win"),
      "INVALID_KEYWORDS":("is not a valid","not a valid word","invalid word"),"_ACTIVE_GAMES":set()}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),"wordseek-tests","exec"),ns)
    return ns

class Button:
    def __init__(self,data=None,text=""): self.data,self.text=data,text
class Row:
    def __init__(self,buttons): self.buttons=buttons
class Markup:
    def __init__(self,rows): self.rows=rows
class Msg:
    message=""
    def __init__(self,text="",payload=b"",rows=None):
        self.raw_text,self.payload=text,payload
        self.reply_markup=Markup(rows or []) if rows is not None else None
        self.sender_id,self.id=99,1
    def __bytes__(self): return self.payload
class Client:
    async def get_messages(self,*a,**k): return None
    async def iter_messages(self,*a,**k):
        if False: yield None

class WordSeekTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.f=load_wordseek_functions()
    def test_explicit_length(self): self.assertEqual(self.f["detect_word_length"](Msg("Find the 6-letter word")),6)
    def test_unknown_length_not_four(self): self.assertEqual(self.f["detect_word_length"](Msg("No size")),0)
    def test_guess_counter_length(self): self.assertEqual(self.f["detect_word_length"](Msg("4/30 guesses"),16),4)
    def test_empty_board_hint(self): self.assertEqual(self.f["extract_from_raw_bytes"](Msg("New game"),5),([],5))
    def test_original_callback_shape(self):
        rows,n=self.f["extract_from_raw_bytes"](Msg("5-letter word",b"button:green:C button:yellow:A button:red:T button:absent:E button:absent:R"))
        self.assertEqual(n,5); self.assertEqual(rows[0],[("green","C"),("yellow","A"),("red","T"),("absent","E"),("absent","R")])
    def test_repeated_identical_tiles_preserved(self):
        rows,n=self.f["extract_from_raw_bytes"](Msg("5-letter word",b"tile:yellow:A tile:yellow:A tile:red:T tile:red:E tile:red:R"))
        self.assertEqual(n,5); self.assertEqual(rows[0].count(("yellow","A")),2)
    def test_markup_prevents_serialized_double_count(self):
        bs=[Button(b"tile:yellow:A"),Button(b"tile:yellow:A"),Button(b"tile:green:C"),Button(b"tile:red:T"),Button(b"tile:red:E")]
        msg=Msg("5-letter word",b"tile:yellow:A tile:yellow:A tile:green:C tile:red:T tile:red:E",[Row(bs)])
        rows,n=self.f["extract_from_raw_bytes"](msg)
        self.assertEqual(n,5); self.assertEqual(rows[0].count(("yellow","A")),2)
    def test_identical_rows_not_collapsed(self):
        row=[Button(b"tile:yellow:A") for _ in range(5)]
        rows,n=self.f["extract_from_raw_bytes"](Msg("5-letter word",rows=[Row(row),Row(row)]))
        self.assertEqual(n,5); self.assertEqual(len(rows),2); self.assertEqual(rows[0],rows[1])
    def test_solver_constraints(self):
        got=self.f["solve_wordseek"](5,["C",".",".",".","."],Counter({"A":1,"C":1}),{"T":0,"E":0,"R":0},{1:{"A"}})
        self.assertIn("CLANG",got); self.assertNotIn("CRANE",got); self.assertNotIn("CLEAN",got)
    def test_board_feedback(self):
        rows=[[("green","C"),("yellow","A"),("red","T"),("absent","E"),("absent","R")]]
        got,green,yellow,red=self.f["get_matches_from_board"](rows,5)
        self.assertEqual(green,["C",".",".",".","."]); self.assertEqual(yellow,{"A"}); self.assertEqual(red,{"T","E","R"})
        self.assertIn("CLANG",got); self.assertNotIn("CRANE",got); self.assertNotIn("CLEAN",got)
    def test_duplicate_letter_maximum(self):
        rows=[[("yellow","A"),("red","O"),("red","A"),("red","T"),("red","S")]]
        got,*_=self.f["get_matches_from_board"](rows,5); self.assertNotIn("BANAL",got)
    def test_minimum_counts_across_guesses(self):
        rows=[[("yellow","A"),("yellow","A"),("red","T"),("red","E"),("red","S")],[("green","A"),("green","A"),("red","O"),("red","R"),("red","N")]]
        got,*_=self.f["get_matches_from_board"](rows,5); self.assertTrue(all(w.count("A")>=2 for w in got))
    def test_conflicting_greens_rejected(self):
        rows=[[("green","A"),("yellow","B"),("red","C")],[("green","D"),("yellow","B"),("red","C")]]
        got,*_=self.f["get_matches_from_board"](rows,3); self.assertEqual(got,[])
    def test_stop_interrupts_wait(self):
        async def run(): return await self.f["_wait_for_update"](Client(),-100,Msg(),None,("",b""),99,game_key=(1,-100),length_hint=5,timeout=16)
        self.assertEqual(asyncio.run(run()),(None,"STOPPED"))

if __name__=="__main__": unittest.main()
