"""Unit tests for cs_reader.py, the C# reader. Standard library only.

Run from the repo root:
    python -m unittest discover -s skills/cs-tree/tests -v

The reader is a pure function of the text, so these tests need no files. The
test for a UTF-16 file is in test_cs_tree.py, because cs_tree decodes files.
outline() writes what the reader found as indented lines: types as
"kind Name(params) : bases", members as "kind: text".
"""

import ast
import random
import sys
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
READER = SCRIPTS / "cs_reader.py"
sys.dont_write_bytecode = True   # keep __pycache__ out of the skill folder
sys.path.insert(0, str(SCRIPTS))

import cs_reader  # noqa: E402  (needs the path set above)


def type_text(cs_type):
    """A type as one line: "static class A<T>(int x) : B", "enum E {A, B}"."""
    head = " ".join(cs_type.modifiers + (cs_type.kind,))
    if cs_type.kind == "delegate":
        return f"{head} {cs_type.returns} {cs_type.name}{cs_type.params}"
    text = f"{head} {cs_type.name}{cs_type.params}"
    if cs_type.bases:
        text += f" : {cs_type.bases}"
    if cs_type.kind == "enum":
        text += " {" + ", ".join(cs_type.values) + "}"
    return text


def outline(text, members=True):
    """What the reader found, as indented lines in source order (no recursion)."""
    lines = []
    stack = [(cs_type, 0) for cs_type in reversed(cs_reader.read_cs(text, members).types)]
    while stack:
        item, depth = stack.pop()
        pad = "  " * depth
        if isinstance(item, cs_reader.CsType):
            lines.append(pad + type_text(item))
        elif isinstance(item, cs_reader.Extension):
            lines.append(pad + item.text)
        else:
            lines.append(f"{pad}{item.kind}: {item.text}")
        if isinstance(item, (cs_reader.CsType, cs_reader.Extension)):
            stack.extend((child, depth + 1) for child in reversed(item.members))
    return lines


def complete(text):
    """True when the reader could follow the text to its end."""
    return cs_reader.read_cs(text).complete


def two_classes(statement):
    """Class A with the statement in a method body, then class B."""
    return f"class A\n{{\n    void M()\n    {{\n        {statement}\n    }}\n}}\nclass B {{ }}\n"


# ---------------------------------------------------------------------------
# C# snippets, also used by the fuzz test
# ---------------------------------------------------------------------------

LITERALS = [   # each holds braces or quotes that must not count
    r'var s = "a { b } \" c";',
    'var s = "}";',
    'var s = @"a "" } {";',
    'var s = @"line one\n}\n{ line three";',
    'var s = @"""quoted"" { text";',
    'var s = $"x {y} {{ }} }}";',
    'var s = $"{(a ? "}" : "{")}";',
    'var s = $"{x:N2} {y,10:0.00} {z:yyyy-MM-dd\'T\'HH}";',
    'var s = $"{$"inner {z} }}"}";',
    'var s = $"{global::System.Math.PI}";',
    'var s = $"{ new { A = 1 }.A }";',
    'var s = $@"a "" {x} }} {{";',
    'var s = @$"a "" {x}";',
    'var s = $@"{x}\n}}\n{{";',
    'var s = """raw { " "" }""";',
    'var s = """\n    { "quoted" }\n    """;',
    'var s = """"has """ inside"""";',
    'var s = $"""interp {x} text""";',
    'var s = $$"""{{x}} and { brace""";',
    'var s = $"""\n  {\n  """;',
    "var c = '{';",
    "var c = '}';",
    "var c = '\"';",
    "var c = '\\'';",
    "var c = '\\\\';",
    "var c = '\\u007B';",
    "var c = '\\x7D';",
    "// a comment with { and \" in it",
    "/* a comment with } and \" in it */",
    "/// <summary>{ doc \" comment</summary>",
    "/* a block comment\n   over } two { lines */",
    "var @class = 1; var @if = @class;",
]

DIRECTIVES = """\
#if NET8_0
public class A : NewBase
#elif NET6_0
public class A : MiddleBase
#else
public class A : OldBase
#endif
{
#region Members
    public int X { get; set; }
#endregion
#pragma warning disable CS0168
    public void M() { }
#pragma warning restore CS0168
#nullable enable
#define LOCAL
#error don't stop here
#warning "a warning"
#line 200 "Other.cs"
}
"""

DIRECTIVE_HEADERS = """\
#if DEBUG
public class DebugLogger
{
#else
public class ReleaseLogger
{
#endif
    public void Log() { }
}
"""

NESTED_DIRECTIVES = """\
#if A
  #if B
public class AB { }
  #else
public class NotB { }
  #endif
#elif C
public class NotA { }
#else
public class NotAC { }
  #if D
public class NotACD { }
  #endif
#endif
public class After { }
"""

DIRECTIVES_IN_STRINGS = '''\
public class A
{
    string s = @"
#if X
}
#endif
";
    string r = """
        #else
        {
        """;
}
public class B { }
'''

ATTRIBUTES = """\
[assembly: InternalsVisibleTo("Tests")]
[module: SomeModule]

namespace App;

[Serializable, Obsolete("old")]
[Generic<int>]
public class A
{
    [JsonPropertyName("x")]
    public int X { get; set; }

    [HttpGet("{id}")]
    [return: NotNull]
    public string Get([FromRoute] int id, [FromQuery(Name = "q")] string? query,
        [Required, StringLength(10)] string name) => "";

    [field: NonSerialized]
    public event EventHandler? Changed;

    public void Arrays(int[] a, string[,] b, int[][] c, [Attr] int[] d, [A][B] int e) { }
}

public class G<[Attr] T, [Other(1)] U> { }
"""

CONSTRAINTS = """\
public class Repo<T, TKey> : IRepo<T> where T : class, IEntity<TKey>, new() where TKey : struct
{
    public T Create<TArg>(TArg arg) where TArg : notnull => new T();
    public static TOut Map<TIn, TOut>(TIn value) where TIn : IConvertible where TOut : new()
    {
        return new TOut();
    }
    public static TNew Make<TNew>() where TNew : new() => new TNew();
}
public interface IRepo<in T> where T : class { }
public delegate TResult Func2<in T, out TResult>(T arg) where T : struct;
"""

NAMESPACES = """\
namespace Outer
{
    namespace Inner.Deep
    {
        public class X { }
    }
    public class Y { }
}
namespace Second { public class Z { } }
public class Global { }
"""

VISIBILITY = """\
public class Outer
{
    public class PublicNested { public int A { get; set; } }
    internal class InternalNested { }
    protected class ProtectedNested { }
    private protected class PrivateProtected { }
    protected internal class ProtectedInternal { }
    private class PrivateNested { public class Deeper { public int D { get; set; } } }
    class NoAccess { public int Hidden { get; set; } }
    public int Shown { get; set; }
    private int NotShown { get; set; }
    int AlsoNotShown { get; set; }
    internal void InternalMethod() { }
    protected virtual void ProtectedMethod() { }
    private void PrivateMethod() { }
    void NoAccessMethod() { }
    public struct S { }
    public interface I { void M(); }
    public enum E { A }
    public delegate void D();
    public record R(int X);
}
internal class InternalTop { }
class NoAccessTop { int Hidden { get; set; } }
file class FileTop { }
"""

MODIFIERS = """\
public static partial class Ext { }
public abstract partial class Base { public abstract void Run(); }
public sealed partial class Sealed { }
partial class P { }
public static class S { }
public abstract class A { }
public partial record PR;
public partial struct PS { }
public partial interface PI { }
public unsafe class U { }
public new class N { }
"""

RECORDS = """\
public record R1(int A);
public record class R2(string B);
public record struct R3(int X, int Y);
public readonly record struct R4(double Lat, double Lng);
public sealed record R5(
    int Id,
    [property: JsonPropertyName("name")] string Name,
    [Range(1, 10)] int Rank = 5);
public record R6 : Base { public string Extra { get; init; } = ""; }
public abstract record Shape;
public record Circle(double R) : Shape;
public record Derived(int X, int Y) : Base(X), IThing { public int Sum => X + Y; }
public struct Point(int x, int y) { public int X => x; }
public ref struct Span2 { public int Length; }
public readonly struct Money { public decimal Amount { get; } }
public readonly ref struct Both { }
public class Primary(ILogger<Primary> logger, int size = 10) : BaseClass(size) { }
public sealed class Converter() : ValueConverter<DateTime, DateTime>(a => a, b => b);
"""

INTERFACES = """\
public interface IShape
{
    double Area { get; }
    string Name { get; set; }
    double Perimeter();
    void Describe() => Console.WriteLine(Name);
    static abstract IShape Create(double size);
    static virtual int Sides => 0;
    private void Helper() { }
    public static IShape Default => null!;
    event EventHandler Changed;
    string this[int i] { get; }
    static abstract IShape operator +(IShape a, IShape b);
    void IOther.Explicit() { }
    int IOther.Prop => 1;
    int IOther.this[int i] => i;
    event EventHandler IOther.Moved { add { } remove { } }
    protected internal void Pi();
    public class Nested { }
    private class Hidden { }
}
"""

ENUMS = """\
public enum Flags : byte
{
    None = 0,
    A = 1,
    B = 1 << 2,
    [Description("both, really")]
    C = A | B,
    D = (int)(A + 1),
    E,
}
enum Empty { }
public enum Plain { X, Y, Z }
"""

DELEGATES_AND_EVENTS = """\
public delegate void Handler(object sender, EventArgs e);
public delegate T Factory<out T>() where T : new();
public delegate (int a, int b) PairMaker(string s);
internal delegate ref int RefGetter();
public unsafe class Native
{
    public delegate* unmanaged<int, void> Callback;
    public delegate*<int> Ptr { get; set; }
    public event EventHandler A, B;
    public event Action<int>? Typed;
    public event EventHandler Custom { add { } remove { } }
    public event EventHandler WithInit = delegate { };
    public event Func<int, int> Generic;
}
"""

MEMBERS = """\
public class Members
{
    public Members() : this(0) { }
    public Members(int x) : base() => _x = x;
    static Members() { }
    ~Members() { }
    public int Twice(int a) => a * 2;
    public string Name => "n";
    public int this[int i] => i;
    public string this[string key, int index = 0] { get => key; set { } }
    public string Title { get; set; } = "";
    public List<int> Items { get; set; } = [];
    public Options Opts { get; set; } = new() { A = 1, B = { 2 } };
    public int Count { get; private set; }
    public int Init { get; init; }
    public required string Req { get; set; }
    public (int a, string b) Pair() => (1, "x");
    public (int A, string B) Tuple { get; set; }
    public (int, int) Tuple2 => (1, 2);
    public static Members operator +(Members a, Members b) => a;
    public static implicit operator int(Members m) => 0;
    public static explicit operator Members(int i) => new(i);
    public static bool operator ==(Members a, Members b) => true;
    public static bool operator !=(Members a, Members b) => false;
    void IDisposable.Dispose() { }
    public T Generic<T>(T value) where T : IComparable<T> => value;
    public async Task<int> RunAsync(CancellationToken ct = default)
    {
        int Local(int y) => y + 1;
        Func<int, int> f = z => { return z; };
        var o = new { A = 1, B = "}" };
        var s = Local(1) switch { 1 => "one", _ => "{" };
        var obj = new Options { A = 2 };
        void LocalVoid() { }
        return await Task.FromResult(Local(1));
    }
    public virtual void Virtual() { }
    public override string ToString() => "";
    public new void Hide() { }
    public extern void Ext();
    public unsafe int* Ptr() => null;
    public ref int RefReturn() => ref _x;
    public ref readonly int RefReadonly => ref _x;
    public string Spread(
        int first,
        params string[] rest) => "";
    private int _x;
    public const int Max = 5;
    public static readonly int Field = 1;
    public int A = 1, B = 2;
    public Func<int, int> Lambda = x => { return x; };
}
"""

EXTENSIONS = """\
public static class StringExtensions
{
    extension(string text)
    {
        public bool IsBlank => string.IsNullOrWhiteSpace(text);
        public int CountWords() => text.Split(' ').Length;
        private int Hidden() => 0;
        public static string Join(string a, string b) => a + b;
    }

    extension<T>(IEnumerable<T> source) where T : class
    {
        public IEnumerable<T> WhereNotNull() => source.Where(x => x != null);
    }

    public static string Old(this string s) => s;
}
"""

TOP_LEVEL = """\
using System;
using static System.Math;
using Alias = System.Collections.Generic.List<int>;
global using G = System.Guid;
extern alias Other;

var app = Builder.Create(args);
app.MapGet("/", () => { return "{"; });
app.MapPost("/x", async (HttpContext ctx) =>
{
    if (ctx.Request.Path == "/") { await ctx.Response.WriteAsync("}"); }
});
if (args.Length > 0)
{
    Console.WriteLine(args[0]);
}
else { }
for (int i = 0; i < 3; i++) { Console.WriteLine(i); }
int Add(int a, int b) => a + b;
static void Local() { }
var record = new { Name = "x" };
record.Name.ToString();
app.Run();

public partial class Program { }
public record Settings(string Name);
"""

HARD_CASES = [two_classes(literal) for literal in LITERALS] + [
    DIRECTIVES, DIRECTIVE_HEADERS, NESTED_DIRECTIVES, DIRECTIVES_IN_STRINGS, ATTRIBUTES,
    CONSTRAINTS, NAMESPACES, VISIBILITY, MODIFIERS, RECORDS, INTERFACES, ENUMS,
    DELEGATES_AND_EVENTS, MEMBERS, EXTENSIONS, TOP_LEVEL]

FUZZ_PIECES = (
    "public ", "private ", "internal ", "static ", "partial ", "abstract ", "readonly ", "ref ",
    "class ", "struct ", "interface ", "enum ", "record ", "delegate ", "namespace ", "using ",
    "event ", "operator ", "this", "where ", "new()", "extension", "global::", "file ", "A", "B",
    "C<T>", "T ", "int ", "void ", "Task<int> ", "get; ", "set; ", "init; ", "=> x", "value",
    "{", "}", "(", ")", "[", "]", "<", ">", ";", ",", ".", ":", "::", "=", "==", "!=", "?", "*",
    "~", "\n", "\r\n", "\r", " ", "\t", '"', "'", "@", "$", "$$", "#", "/", "\\", "//", "/*",
    "*/", '"""', '""""', '$"', '@"', '$@"', '@$"', '$$"""', "{{", "}}", "'{'", "'\\''", "'\\\\'",
    "'\\u007B'", "@class", "\ufeff", "\u00e9", "\u4e2d", "\x00", "\x0c", "\u2028",
    "#if X\n", "#elif Y\n", "#else\n", "#endif\n", "#region r\n", "#endregion\n",
    "#pragma warning disable\n", "// <auto-generated/>\n",
)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class BlankCodeTests(unittest.TestCase):
    """The first pass: comments, directives and literals are blanked, newlines kept."""

    def test_braces_and_quotes_in_literals_and_comments_do_not_count(self):
        for literal in LITERALS:
            with self.subTest(literal=literal):
                text = two_classes(literal)
                self.assertEqual(outline(text, members=False), ["class A", "class B"])
                self.assertTrue(complete(text))
                blanked = cs_reader.blank_code(literal)
                self.assertNotIn("{", blanked)
                self.assertNotIn("}", blanked)
                self.assertEqual(blanked.count("\n"), literal.count("\n"))

    def test_what_the_blanked_text_looks_like(self):
        examples = {
            'x = "plain text";': 'x = "plain text";',
            'x = "has, a comma";': 'x = "...";',
            'x = "";': 'x = "";',
            'x = @"C:\\temp";': 'x = @"...";',
            'x = $"hi {name}";': 'x = $"...";',
            'x = $"hi";': 'x = $"hi";',
            'x = """raw""";': 'x = "...";',
            'x = $$"""raw""";': 'x = $$"...";',
            "x = 'a';": "x = 'a';",
            "x = '{';": "x = '...';",
            "x = '\\x7D';": "x = '...';",
            "x = '\\u007B';": "x = '...';",
            "x = '\\'';": "x = '...';",
            'x = @"a "" b";': 'x = @"...";',
            'x = $@"a "" {b}";': 'x = $@"...";',
            "a // note": "a  ",
            "a /* note */ b": "a   b",
            "x = @class;": "x = @class;",
        }
        for code, blanked in examples.items():
            with self.subTest(code=code):
                self.assertEqual(cs_reader.blank_code(code), blanked)

    def test_unterminated_string_ends_at_the_line_end(self):
        text = ('public class A\n{\n    public void M() { var s = "unterminated { ;\n    }\n'
                '    public int X { get; set; }\n}\npublic class B { }\n')
        self.assertEqual(outline(text), ["class A", "  method: void M()", "  property: int X",
                                         "class B"])
        self.assertTrue(complete(text))

    def test_lone_apostrophe_is_a_plain_character(self):
        self.assertEqual(cs_reader.blank_code("a ' b { c"), "a ' b { c")
        text = "public class A { int x = 1 ' 2; public int Y { get; } }\npublic class B { }"
        self.assertEqual(outline(text), ["class A", "  property: int Y", "class B"])

    def test_at_identifiers(self):
        text = ("public class @class\n{\n    public int @event { get; set; }\n"
                "    public void @if(int @int) { }\n}\n")
        self.assertEqual(outline(text), ["class @class", "  property: int @event",
                                         "  method: void @if(int @int)"])


class DirectiveTests(unittest.TestCase):
    """#if keeps its first branch; every directive line is dropped."""

    def test_if_elif_else_keeps_the_if_branch(self):
        self.assertEqual(outline(DIRECTIVES), ["class A : NewBase", "  property: int X",
                                               "  method: void M()"])
        self.assertTrue(complete(DIRECTIVES))

    def test_if_and_else_branches_that_open_different_class_headers(self):
        self.assertEqual(outline(DIRECTIVE_HEADERS), ["class DebugLogger", "  method: void Log()"])
        self.assertTrue(complete(DIRECTIVE_HEADERS))

    def test_nested_groups(self):
        self.assertEqual(outline(NESTED_DIRECTIVES), ["class AB", "class After"])
        self.assertTrue(complete(NESTED_DIRECTIVES))

    def test_directive_like_lines_inside_multi_line_strings(self):
        self.assertEqual(outline(DIRECTIVES_IN_STRINGS, members=False), ["class A", "class B"])
        self.assertTrue(complete(DIRECTIVES_IN_STRINGS))

    def test_stray_else_and_endif_drop_only_their_line(self):
        text = "public class A { }\n#else\npublic class B { }\n#endif\npublic class C { }\n"
        self.assertEqual(outline(text), ["class A", "class B", "class C"])

    def test_directive_on_the_first_line_and_spaces_after_the_hash(self):
        text = "#  if X\npublic class A { }\n  #  else\npublic class B { }\n#endif"
        self.assertEqual(outline(text), ["class A"])


class AttributeTests(unittest.TestCase):
    """Attributes on assemblies, types, members, parameters and type parameters."""

    def test_attributes_are_skipped(self):
        self.assertEqual(outline(ATTRIBUTES), [
            "class A",
            "  property: int X",
            "  method: string Get(int id, string? query, string name)",
            "  event: event EventHandler? Changed",
            "  method: void Arrays(int[] a, string[,] b, int[][] c, int[] d, int e)",
            "class G<T, U>",
        ])
        self.assertTrue(complete(ATTRIBUTES))

    def test_strip_attributes_keeps_array_brackets(self):
        text = cs_reader.strip_attributes("([A] int[] a, [B(1)][C] string[,] b, [D] int[][] c)")
        self.assertEqual(cs_reader.tidy(text), "(int[] a, string[,] b, int[][] c)")

    def test_attributes_inside_an_indexer_list(self):
        text = "public class C { public int this[[NotNull] string key, int[] i] => 0; }"
        self.assertEqual(outline(text), ["class C", "  indexer: int this[string key, int[] i]"])


class ConstraintTests(unittest.TestCase):
    """where clauses are never shown."""

    def test_type_and_method_constraints(self):
        self.assertEqual(outline(CONSTRAINTS), [
            "class Repo<T, TKey> : IRepo<T>",
            "  method: T Create<TArg>(TArg arg)",
            "  method: TOut Map<TIn, TOut>(TIn value)",
            "  method: TNew Make<TNew>()",
            "interface IRepo<in T>",
            "delegate TResult Func2<in T, out TResult>(T arg)",
        ])
        self.assertTrue(complete(CONSTRAINTS))


class NamespaceTests(unittest.TestCase):
    """The namespace of each top-level type."""

    @staticmethod
    def namespaces(text):
        return [(cs_type.name, cs_type.namespace) for cs_type in cs_reader.read_cs(text).types]

    def test_file_scoped(self):
        self.assertEqual(self.namespaces("namespace A.B;\npublic class X { }\nclass Y { }"),
                         [("X", "A.B"), ("Y", "A.B")])

    def test_block_nested_and_several(self):
        self.assertEqual(self.namespaces(NAMESPACES), [
            ("X", "Outer.Inner.Deep"), ("Y", "Outer"), ("Z", "Second"), ("Global", "")])

    def test_global_namespace(self):
        self.assertEqual(self.namespaces("using System;\npublic class G { }"), [("G", "")])

    def test_nested_types_have_no_namespace_of_their_own(self):
        reading = cs_reader.read_cs("namespace N;\npublic class O { public class I { } }")
        self.assertEqual(reading.types[0].members[0].namespace, "")


class TypeTests(unittest.TestCase):
    """Kinds, kept modifiers, records, structs, interfaces, enums, delegates."""

    def test_visibility_rule(self):
        self.assertEqual(outline(VISIBILITY), [
            "class Outer",
            "  class PublicNested",
            "    property: int A",
            "  class InternalNested",
            "  class ProtectedNested",
            "  class PrivateProtected",
            "  class ProtectedInternal",
            "  property: int Shown",
            "  method: void InternalMethod()",
            "  method: void ProtectedMethod()",
            "  struct S",
            "  interface I",
            "    method: void M()",
            "  enum E {A}",
            "  delegate void D()",
            "  record R(int X)",
            "class InternalTop",
            "class NoAccessTop",
            "class FileTop",
        ])

    def test_kept_modifiers_and_partial_types(self):
        self.assertEqual(outline(MODIFIERS), [
            "static partial class Ext", "abstract partial class Base", "  method: void Run()",
            "partial class Sealed", "partial class P", "static class S", "abstract class A",
            "partial record PR", "partial struct PS", "partial interface PI", "class U",
            "class N"])

    def test_records_and_structs(self):
        self.assertEqual(outline(RECORDS), [
            "record R1(int A)",
            "record R2(string B)",
            "record struct R3(int X, int Y)",
            "record struct R4(double Lat, double Lng)",
            "record R5(int Id, string Name, int Rank = 5)",
            "record R6 : Base",
            "  property: string Extra",
            "abstract record Shape",
            "record Circle(double R) : Shape",
            "record Derived(int X, int Y) : Base, IThing",
            "  property: int Sum",
            "struct Point(int x, int y)",
            "  property: int X",
            "struct Span2",
            "struct Money",
            "  property: decimal Amount",
            "struct Both",
            "class Primary(ILogger<Primary> logger, int size = 10) : BaseClass",
            "class Converter() : ValueConverter<DateTime, DateTime>",
        ])
        self.assertTrue(complete(RECORDS))

    def test_interfaces(self):
        self.assertEqual(outline(INTERFACES), [
            "interface IShape",
            "  property: double Area",
            "  property: string Name",
            "  method: double Perimeter()",
            "  method: void Describe()",
            "  method: IShape Create(double size)",
            "  property: int Sides",
            "  property: IShape Default",
            "  event: event EventHandler Changed",
            "  indexer: string this[int i]",
            "  method: void Pi()",
            "  class Nested",
        ])

    def test_enums(self):
        self.assertEqual(outline(ENUMS), ["enum Flags : byte {None, A, B, C, D, E}",
                                          "enum Empty {}", "enum Plain {X, Y, Z}"])
        self.assertTrue(complete(ENUMS))

    def test_delegates_and_events(self):
        self.assertEqual(outline(DELEGATES_AND_EVENTS), [
            "delegate void Handler(object sender, EventArgs e)",
            "delegate T Factory<out T>()",
            "delegate (int a, int b) PairMaker(string s)",
            "delegate ref int RefGetter()",
            "class Native",
            "  property: delegate*<int> Ptr",
            "  event: event EventHandler A, B",
            "  event: event Action<int>? Typed",
            "  event: event EventHandler Custom",
            "  event: event EventHandler WithInit",
            "  event: event Func<int, int> Generic",
        ])
        self.assertTrue(complete(DELEGATES_AND_EVENTS))

    def test_without_members_only_types(self):
        self.assertEqual(outline(VISIBILITY, members=False), [
            "class Outer", "  class PublicNested", "  class InternalNested",
            "  class ProtectedNested", "  class PrivateProtected", "  class ProtectedInternal",
            "  struct S", "  interface I", "  enum E {}", "  delegate void D()",
            "  record R(int X)",
            "class InternalTop", "class NoAccessTop", "class FileTop"])


class MemberTests(unittest.TestCase):
    """Constructors, methods, properties, indexers and events; what is left out."""

    def test_members(self):
        self.assertEqual(outline(MEMBERS), [
            "class Members",
            "  constructor: Members()",
            "  constructor: Members(int x)",
            "  method: int Twice(int a)",
            "  property: string Name",
            "  indexer: int this[int i]",
            "  indexer: string this[string key, int index = 0]",
            "  property: string Title",
            "  property: List<int> Items",
            "  property: Options Opts",
            "  property: int Count",
            "  property: int Init",
            "  property: string Req",
            "  method: (int a, string b) Pair()",
            "  property: (int A, string B) Tuple",
            "  property: (int, int) Tuple2",
            "  method: T Generic<T>(T value)",
            "  method: Task<int> RunAsync(CancellationToken ct = default)",
            "  method: void Virtual()",
            "  method: string ToString()",
            "  method: void Hide()",
            "  method: void Ext()",
            "  method: int* Ptr()",
            "  method: ref int RefReturn()",
            "  property: ref readonly int RefReadonly",
            "  method: string Spread(int first, params string[] rest)",
        ])
        self.assertTrue(complete(MEMBERS))

    def test_static_constructor_and_finalizer_are_not_shown_even_when_public(self):
        text = "public interface I { static I() { } }\npublic class C { public ~C() { } }"
        self.assertEqual(outline(text), ["interface I", "class C"])

    def test_compound_assignment_operators_do_not_hide_the_next_members(self):
        # C# 14 lets a type define "+=" and the other compound assignment operators.
        text = ("public struct V\n{\n"
                "    public void operator +=(V o) { X += o.X; }\n"
                "    public void operator checked -=(V o) { X -= o.X; }\n"
                "    public void operator *=(V o) { }\n"
                "    public void operator /=(V o) { }\n"
                "    public void operator %=(V o) { }\n"
                "    public void operator &=(V o) { }\n"
                "    public void operator |=(V o) { }\n"
                "    public void operator ^=(V o) { }\n"
                "    public void operator <<=(int n) { }\n"
                "    public void operator >>>=(int n) { }\n"
                "    public void Scale(double f) { }\n"
                "    public class Inner { }\n"
                "    public double X { get; set; }\n"
                "}\n")
        self.assertEqual(outline(text), [
            "struct V", "  method: void Scale(double f)", "  class Inner", "  property: double X"])
        self.assertEqual(outline(text, members=False), ["struct V", "  class Inner"])
        self.assertTrue(complete(text))

    def test_extension_blocks(self):
        self.assertEqual(outline(EXTENSIONS), [
            "static class StringExtensions",
            "  extension(string text)",
            "    property: bool IsBlank",
            "    method: int CountWords()",
            "    method: string Join(string a, string b)",
            "  extension<T>(IEnumerable<T> source)",
            "    method: IEnumerable<T> WhereNotNull()",
            "  method: string Old(this string s)",
        ])
        self.assertEqual(outline(EXTENSIONS, members=False), ["static class StringExtensions"])

    def test_top_level_statements(self):
        self.assertEqual(outline(TOP_LEVEL), ["partial class Program",
                                              "record Settings(string Name)"])
        self.assertTrue(complete(TOP_LEVEL))

    def test_parameter_text_is_one_tidy_line(self):
        text = ("public class C\n{\n    public void M( int  a ,\n"
                "        Dictionary< string , int >  b = null ,\n"
                "        string c = \"x y\" )\n    { }\n}\n")
        expected = 'void M(int a, Dictionary<string, int> b = null, string c = "x y")'
        self.assertEqual(outline(text)[1], "  method: " + expected)


class RobustnessTests(unittest.TestCase):
    """Odd input: unbalanced braces, unterminated literals, line ends, deep nesting, speed."""

    def test_missing_brace(self):
        text = "public class A { public void M() { }"
        self.assertEqual(outline(text), ["class A", "  method: void M()"])
        self.assertFalse(complete(text))

    def test_extra_brace(self):
        text = "public class A { }\n}\npublic class B { }"
        self.assertEqual(outline(text), ["class A", "class B"])
        self.assertFalse(complete(text))

    def test_unterminated_comment_and_strings(self):
        cases = {
            "public class A { } /* never closed { class B { }": (["class A"], True),
            'public class A { string s = @"never closed': (["class A"], False),
            'public class A { string s = """never closed': (["class A"], False),
            'public class A { string s = $"never {closed': (["class A"], False),
        }
        for text, (lines, done) in cases.items():
            with self.subTest(text=text):
                self.assertEqual(outline(text), lines)
                self.assertEqual(complete(text), done)

    def test_empty_and_comment_only_files(self):
        for text in ("", "   \n\n", "// just a comment\n/* and a block */\n/// and docs\n"):
            with self.subTest(text=text):
                reading = cs_reader.read_cs(text)
                self.assertEqual((reading.types, reading.complete), ([], True))

    def test_crlf_cr_and_bom_read_like_lf(self):
        expected = outline(MEMBERS)
        self.assertEqual(outline(MEMBERS.replace("\n", "\r\n")), expected)
        self.assertEqual(outline(MEMBERS.replace("\n", "\r")), expected)
        self.assertEqual(outline("\ufeff" + MEMBERS), expected)
        self.assertEqual(outline("// note\rpublic class A { }"), ["class A"])

    def test_deep_nesting_needs_no_recursion(self):
        depth = 5000
        braces = "public class A { public void M() {" + "{" * depth + "}" * depth + "} }"
        self.assertEqual(outline(braces), ["class A", "  method: void M()"])
        self.assertTrue(complete(braces))
        parens = "public class A { public void M(" + "(" * depth + ")" * depth + ") { } }"
        self.assertTrue(complete(parens))
        strings = two_classes("var s = " + '$"{' * depth + "x" + '}"' * depth + ";")
        self.assertEqual(outline(strings, members=False), ["class A", "class B"])
        groups = "#if A\n" * depth + "public class A { }\n" + "#endif\n" * depth
        self.assertEqual(outline(groups), ["class A"])
        classes = "public class A {" * depth + "}" * depth
        lines = outline(classes, members=False)
        self.assertEqual(len(lines), depth)
        self.assertEqual(lines[-1], "  " * (depth - 1) + "class A")
        private = "class A {" * depth + "}" * depth   # nested types without access are hidden
        self.assertEqual(outline(private), ["class A"])

    def test_odd_inputs_finish_quickly(self):
        cases = {
            "open braces": "{" * 100000, "close braces": "}" * 100000,
            "open parens": "(" * 100000, "open brackets": "[" * 100000,
            "angles": "class A<" + "<" * 100000, "quotes": '"' * 100001,
            "apostrophes": "'" * 100000, "dollars": "class A " + "$" * 100000 + " { }",
            "ats": "class A " + "@" * 100000 + " { }", "verbatim starts": '@"' * 50000,
            "nested holes": '$"{' * 20000, "comment starts": "/*" * 50000,
            "if lines": "#if X\n" * 20000, "else lines": "#if X\n" + "#else\n" * 20000,
            "operators": "class C { " + "operator=" * 20000 + " }", "equals": "=" * 100000,
            "where clauses": "class C<T> " + "where T : " * 20000 + "{ }",
            "many members": "public class C {" + "public int P { get; set; }\n" * 20000 + "}",
            "parameter attributes": "public class C { public void M(" + "[A] int a, " * 20000
                                    + "int z) { } }",
            "big enum": "enum E {" + "V = 1, " * 50000 + "}",
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                start = time.perf_counter()
                for members in (True, False):
                    self.assertIsInstance(cs_reader.read_cs(text, members), cs_reader.Reading)
                self.assertLess(time.perf_counter() - start, 5.0)

    def test_fuzz_never_raises(self):
        rng = random.Random(20261129)
        for number in range(2000):
            parts = []
            for _ in range(rng.randint(1, 30)):
                if rng.random() < 0.2:
                    case = rng.choice(HARD_CASES)
                    start, end = sorted(rng.randrange(len(case) + 1) for _ in range(2))
                    parts.append(case[start:end])
                else:
                    parts.append(rng.choice(FUZZ_PIECES))
            text = "".join(parts)
            try:
                blanked = cs_reader.blank_code(text)
                for members in (True, False):
                    reading = cs_reader.read_cs(text, members)
                    self.assertIsInstance(reading, cs_reader.Reading)
                cs_reader.has_generated_header(text)
            except Exception as error:  # report the input that failed
                self.fail(f"snippet {number} raised {error!r}: {text!r}")
            lines = text.replace("\r\n", "\n").replace("\r", "\n")
            self.assertEqual(blanked.count("\n"), lines.count("\n"), repr(text))


class GeneratedHeaderTests(unittest.TestCase):
    """The <auto-generated> comment at the top of a file, as Roslyn checks it."""

    def test_generated(self):
        for text in (
                "// <auto-generated/>\nusing System;",
                "//----\n// <auto-generated>\n//   text\n// </auto-generated>\n//----\n"
                "class A { }",
                "// <autogenerated />\n",
                "/* <Auto-Generated> */ class A { }",
                "\ufeff\n\n   // <AUTO-GENERATED/>\n",
                "#pragma warning disable\n// <auto-generated/>\n",
                "// first comment\n\n/* second\n   <auto-generated> */\nnamespace N;"):
            with self.subTest(text=text):
                self.assertTrue(cs_reader.has_generated_header(text))

    def test_not_generated(self):
        for text in ("", "using System;\n// <auto-generated/>\n", "// hand written\nclass A { }",
                     "// see the auto-generated docs\n", "class A { } // <auto-generated/>"):
            with self.subTest(text=text):
                self.assertFalse(cs_reader.has_generated_header(text))


class CodeTests(unittest.TestCase):
    """Rules for cs_reader.py itself."""

    @classmethod
    def setUpClass(cls):
        cls.source = READER.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_parses_as_python_3_9(self):
        ast.parse(self.source, feature_version=(3, 9))

    def test_imports_only_the_standard_library(self):
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("pps_shared", imported)
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("needs Python 3.10 or newer to list standard modules")
        self.assertEqual(imported - set(sys.stdlib_module_names), set())

    def test_no_function_calls_itself(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef):
                called = {getattr(call.func, "id", getattr(call.func, "attr", None))
                          for call in ast.walk(node) if isinstance(call, ast.Call)}
                with self.subTest(function=node.name):
                    self.assertNotIn(node.name, called)

    def test_no_file_access(self):
        names = {getattr(node, "id", None) for node in ast.walk(self.tree)}
        self.assertNotIn("open", names)

    def test_usage_docstring(self):
        self.assertIn("Usage:", cs_reader.__doc__)
        self.assertIn("read_cs(text)", cs_reader.__doc__)

    def test_no_em_dashes(self):
        self.assertNotIn(chr(0x2014), self.source)  # the em dash character


if __name__ == "__main__":
    unittest.main()
