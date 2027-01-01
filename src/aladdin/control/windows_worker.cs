// The Windows side of /do: it reads and operates windows. windows.py starts it and sends one line
// of JSON per request. It does what it is told; windows.py and rules.py decide what is allowed.
// It has no network code, writes no files and never shows what it read in an error.
//
// Windows compiles this file itself at every start, so only C# 5 can be used.
using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Automation;

public class Refused : Exception
{
    public Refused(string message) : base(message) { }
}

public static class WindowsWorker
{
    const int MostItems = 400;
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 50000000 };
    static readonly HashSet<string> Apps = new HashSet<string>();
    static readonly HashSet<int> visited = new HashSet<int>(); // windows inside the one that was read
    static List<AutomationElement> seen = new List<AutomationElement>();
    static List<IntPtr> seenIn = new List<IntPtr>(); // the top window of each item
    static List<string> seenText = new List<string>(); // what each item held, in full
    static IntPtr seenWindow = IntPtr.Zero;
    static int seenNumber = 0;

    public static void Run()
    {
        Native.SetProcessDpiAwarenessContext((IntPtr)(-4)); // or positions would be wrong
        var thread = new Thread(Serve);
        thread.SetApartmentState(ApartmentState.MTA);
        thread.Start();
        thread.Join();
    }

    static void Serve()
    {
        var utf8 = new UTF8Encoding(false);
        var input = new StreamReader(Console.OpenStandardInput(), utf8);
        var output = new StreamWriter(Console.OpenStandardOutput(), utf8);
        output.AutoFlush = true;
        output.WriteLine("{\"ready\":true}");
        // If Aladdin itself ends, this program ends too, also in the middle of typing.
        var lines = new BlockingCollection<string>();
        var listener = new Thread(delegate()
        {
            string received;
            while ((received = input.ReadLine()) != null) lines.Add(received);
            Environment.Exit(0);
        });
        listener.IsBackground = true;
        listener.Start();
        foreach (string line in lines.GetConsumingEnumerable())
        {
            object answer;
            try { answer = Do(Json.Deserialize<Dictionary<string, object>>(line)); }
            catch (Refused error) { answer = Problem(error.Message); }
            catch (ElementNotAvailableException) { answer = Problem("It is no longer there."); }
            catch (ElementNotEnabledException) { answer = Problem("It is switched off at the moment."); }
            catch (Exception error) { answer = Problem("Windows refused it (" + error.GetType().Name + ")."); }
            output.WriteLine(Json.Serialize(answer));
        }
    }

    static object Problem(string text) { return new Dictionary<string, object> { { "error", text } }; }

    static object Do(Dictionary<string, object> ask)
    {
        switch ((string)ask["do"])
        {
            case "apps": return ListApps();
            case "open": return Open((string)ask["app"]);
            case "windows": return ListWindows();
            case "about": return About(new IntPtr(Convert.ToInt64(ask["window"])));
            case "look": return Look(Handle(ask), Convert.ToInt32(ask["look"]));
            case "front": BringToFront(TopOf(Handle(ask))); return true;
            case "press": return Press(Element(ask));
            case "choose": return Choose(Untouched(ask), (string)ask["choice"]);
            case "write": return Write(Untouched(ask), HomeOf(ask), (string)ask["text"], (bool)ask["enter"]);
            case "scroll": return Scroll(TopOf(Handle(ask)), (bool)ask["down"]);
            case "keys": return Keys(TopOf(Handle(ask)), ((IEnumerable)ask["keys"]).Cast<object>().Select(Convert.ToUInt16).ToArray());
            case "click": return Click(TopOf(Handle(ask)), Convert.ToInt32(ask["x"]), Convert.ToInt32(ask["y"]));
            case "close": return Close(TopOf(Handle(ask)));
            default: throw new Refused("Unknown request.");
        }
    }

    // --- apps and windows ---------------------------------------------------------------------

    static object ListApps()
    {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application"));
        var found = new List<object>();
        Apps.Clear();
        foreach (dynamic item in shell.NameSpace("shell:AppsFolder").Items())
        {
            string id = item.Path;
            Apps.Add(id);
            found.Add(new Dictionary<string, object> {
                { "id", id }, { "name", (string)item.Name },
                { "target", item.ExtendedProperty("System.Link.TargetParsingPath") as string ?? "" } });
        }
        return found;
    }

    static object Open(string id)
    {
        // Only an entry of the Start menu. Never a path, an address or a command.
        if (!Apps.Contains(id) || id.Contains("\"")) throw new Refused("This app is not in the Start menu.");
        Process.Start("explorer.exe", "\"shell:AppsFolder\\" + id + "\"").Dispose();
        return true;
    }

    static object ListWindows()
    {
        var found = new List<object>();
        Native.EnumWindows(delegate(IntPtr window, IntPtr unused)
        {
            if (IsShown(window) && Title(window).Length > 0 && Native.GetAncestor(window, 3) == window)
                found.Add(About(window));
            return true;
        }, IntPtr.Zero);
        return new Dictionary<string, object> { { "windows", found }, { "asks", Asks() } };
    }

    static bool IsShown(IntPtr window)
    {
        int cloaked;
        Native.DwmGetWindowAttribute(window, 14, out cloaked, 4); // hidden on another desktop, or asleep
        return Native.IsWindowVisible(window) && cloaked == 0;
    }

    static Dictionary<string, object> About(IntPtr window)
    {
        if (!Native.IsWindow(window)) return new Dictionary<string, object> { { "closed", true } };
        var about = Owners(new List<IntPtr> { window, TopOf(window) });
        about["window"] = window.ToInt64();
        about["title"] = Title(window);
        return about;
    }

    // Who these windows belong to. Store apps live inside a frame of another program, so the
    // programs of the windows inside count too.
    static Dictionary<string, object> Owners(List<IntPtr> windows)
    {
        var ids = new List<uint>();
        foreach (IntPtr window in windows)
        {
            if (!ids.Contains(ProcessOf(window))) ids.Add(ProcessOf(window));
            Native.EnumChildWindows(window, delegate(IntPtr child, IntPtr unused)
            {
                uint id = ProcessOf(child);
                if (!ids.Contains(id)) ids.Add(id);
                return true;
            }, IntPtr.Zero);
        }
        var names = new List<string>();
        var paths = new List<string>();
        var apps = new List<string> { AppOfWindow(windows[0]) };
        foreach (uint id in ids)
        {
            try { using (var process = Process.GetProcessById((int)id)) names.Add(process.ProcessName.ToLowerInvariant()); }
            catch (ArgumentException) { continue; } // it has just ended
            catch (InvalidOperationException) { continue; }
            IntPtr handle = Native.OpenProcess(0x1000, false, id);
            if (handle == IntPtr.Zero) continue;
            var text = new StringBuilder(1024);
            int length = text.Capacity;
            if (Native.QueryFullProcessImageName(handle, 0, text, ref length)) paths.Add(text.ToString());
            text = new StringBuilder(1024);
            length = text.Capacity;
            if (Native.GetApplicationUserModelId(handle, ref length, text) == 0) apps.Add(text.ToString());
            Native.CloseHandle(handle);
        }
        return new Dictionary<string, object> {
            { "programs", names }, { "paths", paths }, { "apps", apps.Where(app => app.Length > 0).Distinct().ToList() } };
    }

    // The app a window says it belongs to. A frame says so even while its app sleeps.
    static string AppOfWindow(IntPtr window)
    {
        var kind = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");
        IPropertyStore store;
        if (Native.SHGetPropertyStoreForWindow(window, ref kind, out store) != 0) return "";
        try
        {
            var key = new PropertyKey { Set = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Number = 5 };
            PropertyValue value;
            if (store.GetValue(ref key, out value) != 0) return "";
            string text = value.Type == 31 ? Marshal.PtrToStringUni(value.Pointer) : "";
            Native.PropVariantClear(ref value);
            return text ?? "";
        }
        finally { Marshal.ReleaseComObject(store); }
    }

    // What only the owner can answer. Windows shows these on a screen of their own.
    static string Asks()
    {
        foreach (string name in new[] { "LogonUI", "consent", "CredentialUIBroker" })
        {
            var running = Process.GetProcessesByName(name);
            foreach (var process in running) process.Dispose();
            if (running.Length > 0) return name.ToLowerInvariant();
        }
        return "";
    }

    static uint ProcessOf(IntPtr window)
    {
        uint id;
        Native.GetWindowThreadProcessId(window, out id);
        return id;
    }

    static string Title(IntPtr window)
    {
        var text = new StringBuilder(300);
        Native.GetWindowText(window, text, text.Capacity);
        return text.ToString();
    }

    static IntPtr Handle(Dictionary<string, object> ask)
    {
        var window = new IntPtr(Convert.ToInt64(ask["window"]));
        if (!Native.IsWindow(window)) throw new Refused("The window is closed.");
        return window;
    }

    // A question in front of a window blocks it. Then the question is the window to work in.
    static IntPtr TopOf(IntPtr window)
    {
        for (int depth = 0; depth < 5 && !Native.IsWindowEnabled(window); depth++)
        {
            IntPtr popup = Native.GetLastActivePopup(window);
            if (popup == window || !IsShown(popup)) break;
            window = popup;
        }
        return window;
    }

    // Menus and small windows that belong to this one and are open now.
    static List<IntPtr> Extras(IntPtr window)
    {
        var found = new List<IntPtr>();
        Native.EnumWindows(delegate(IntPtr other, IntPtr unused)
        {
            if (other == window || !IsShown(other)) return true;
            IntPtr owner = other;
            for (int depth = 0; depth < 5 && owner != IntPtr.Zero && owner != window; depth++) owner = Native.GetWindow(owner, 4);
            if (owner == window || (ClassOf(other) == "#32768" && ProcessOf(other) == ProcessOf(window))) found.Add(other);
            return true;
        }, IntPtr.Zero);
        return found;
    }

    static object Close(IntPtr window)
    {
        object pattern;
        if (!AutomationElement.FromHandle(window).TryGetCurrentPattern(WindowPattern.Pattern, out pattern))
            throw new Refused("This window cannot be closed this way.");
        return InTime(delegate { ((WindowPattern)pattern).Close(); });
    }

    // --- seeing -------------------------------------------------------------------------------

    static readonly AutomationProperty[] Wanted = {
        AutomationElement.NameProperty, AutomationElement.ControlTypeProperty, AutomationElement.IsEnabledProperty,
        AutomationElement.IsOffscreenProperty, AutomationElement.IsPasswordProperty, AutomationElement.AutomationIdProperty,
        AutomationElement.IsInvokePatternAvailableProperty, AutomationElement.IsValuePatternAvailableProperty,
        AutomationElement.IsTogglePatternAvailableProperty, AutomationElement.IsSelectionItemPatternAvailableProperty,
        AutomationElement.IsExpandCollapsePatternAvailableProperty, ValuePattern.ValueProperty,
        AutomationElement.IsTextPatternAvailableProperty, AutomationElement.NativeWindowHandleProperty,
        ValuePattern.IsReadOnlyProperty, ExpandCollapsePattern.ExpandCollapseStateProperty, TogglePattern.ToggleStateProperty, SelectionItemPattern.IsSelectedProperty,
    };

    static object Look(IntPtr asked, int number)
    {
        if (Native.IsIconic(asked)) { Native.ShowWindow(asked, 9); Thread.Sleep(300); } // minimized, it shows nothing
        IntPtr window = TopOf(asked);
        seen = new List<AutomationElement>();
        seenIn = new List<IntPtr>();
        seenText = new List<string>();
        seenWindow = window;
        seenNumber = number;
        visited.Clear();
        var items = new List<object>();
        var all = new List<IntPtr> { window };
        Read(window, items);
        foreach (IntPtr extra in Extras(window))
        {
            if (visited.Contains(extra.ToInt32())) continue; // Windows already showed it as a part of the window
            all.Add(extra);
            try { Read(extra, items); }
            catch (ElementNotAvailableException) { } // a menu that has just closed
        }
        var answer = Owners(all);
        answer["title"] = Title(window);
        answer["items"] = items;
        answer["cut"] = items.Count >= MostItems;
        answer["asks"] = Asks();
        return answer;
    }

    static void Read(IntPtr window, List<object> items)
    {
        var request = new CacheRequest();
        foreach (var property in Wanted) request.Add(property);
        request.TreeScope = TreeScope.Subtree;
        request.TreeFilter = Automation.ControlViewCondition;
        var root = AutomationElement.FromHandle(window).GetUpdatedCache(request);
        bool isQuestion = IsQuestion(window);
        if (isQuestion && window != seenWindow && root.Cached.Name.Length > 0)
        {
            seen.Add(root);
            seenIn.Add(window);
            seenText.Add("");
            items.Add(new Dictionary<string, object> {
                { "kind", "Text" }, { "name", OneLine(root.Cached.Name, 200) }, { "value", "" }, { "state", "" },
                { "write", false }, { "press", false }, { "secret", false }, { "choices", new List<string>() } });
        }
        Walk(root, window, "", isQuestion, items);
    }

    // A window that belongs to another one, such as "Do you want to save?".
    static bool IsQuestion(IntPtr window)
    {
        return Native.GetWindow(window, 4) != IntPtr.Zero || ClassOf(window) == "#32770";
    }

    static string ClassOf(IntPtr window)
    {
        var kind = new StringBuilder(50);
        Native.GetClassName(window, kind, kind.Capacity);
        return kind.ToString();
    }

    static void Walk(AutomationElement parent, IntPtr home, string buttonName, bool isQuestion, List<object> items)
    {
        foreach (AutomationElement element in parent.CachedChildren)
        {
            if (items.Count >= MostItems) return;
            var type = element.Cached.ControlType;
            if (element.Cached.NativeWindowHandle != 0) visited.Add(element.Cached.NativeWindowHandle);
            if (type == ControlType.TitleBar || type == ControlType.ScrollBar || type == ControlType.Separator || type == ControlType.Thumb) continue;
            string name = OneLine(element.Cached.Name, 200);
            bool isOpen = Has(element, AutomationElement.IsExpandCollapsePatternAvailableProperty)
                && element.GetCachedPropertyValue(ExpandCollapsePattern.ExpandCollapseStateProperty).Equals(ExpandCollapseState.Expanded);
            var choices = type == ControlType.ComboBox ? Choices(element) : new List<string>();
            bool pressable = false;
            if (!element.Cached.IsOffscreen)
            {
                bool secret = element.Cached.IsPassword;
                bool hasValue = Has(element, AutomationElement.IsValuePatternAvailableProperty);
                bool isField = type == ControlType.Edit || type == ControlType.Document;
                bool writable = element.Cached.IsEnabled && !secret && (isField || (type == ControlType.ComboBox && hasValue))
                    && !(hasValue && Has(element, ValuePattern.IsReadOnlyProperty));
                pressable = element.Cached.IsEnabled && !secret && !isField && type != ControlType.Text
                    && (Has(element, AutomationElement.IsInvokePatternAvailableProperty)
                        || Has(element, AutomationElement.IsTogglePatternAvailableProperty)
                        || Has(element, AutomationElement.IsSelectionItemPatternAvailableProperty)
                        || Has(element, AutomationElement.IsExpandCollapsePatternAvailableProperty));
                string text = secret ? "" : type == ControlType.ComboBox ? Held(element)
                    : hasValue ? element.GetCachedPropertyValue(ValuePattern.ValueProperty) as string ?? ""
                    : isField ? TextOf(element) : "";
                string value = OneLine(text, 2000);
                // The names of mere frames say little. In a question they can be the message itself.
                bool isBox = !isQuestion && (type == ControlType.Pane || type == ControlType.Custom);
                bool says = (name.Length > 0 && !isBox && !buttonName.Contains(name)) || (value.Length > 0 && value != buttonName);
                if (writable || pressable || secret || says)
                {
                    seen.Add(element);
                    seenIn.Add(home);
                    seenText.Add(text);
                    items.Add(new Dictionary<string, object> {
                        { "kind", type.ProgrammaticName.Substring("ControlType.".Length) }, { "name", name }, { "value", value },
                        { "state", State(element, isOpen) }, { "write", writable }, { "press", pressable },
                        { "secret", secret }, { "choices", choices } });
                }
            }
            if (type == ControlType.ComboBox && !isOpen) continue;
            Walk(element, home, pressable && name.Length > 0 ? name : buttonName, isQuestion || type == ControlType.Window, items);
        }
    }

    static List<string> Choices(AutomationElement list)
    {
        var found = new List<string>();
        foreach (AutomationElement child in list.CachedChildren)
        {
            string name = OneLine(child.Cached.Name, 200);
            if (child.Cached.ControlType != ControlType.ListItem) found.AddRange(Choices(child));
            else if (name.Length > 0) found.Add(name);
            if (found.Count >= 100) break;
        }
        return found;
    }

    static string TextOf(AutomationElement element)
    {
        object pattern;
        return element.TryGetCurrentPattern(TextPattern.Pattern, out pattern)
            ? ((TextPattern)pattern).DocumentRange.GetText(200000) : "";
    }

    static bool Has(AutomationElement element, AutomationProperty property)
    {
        object value = element.GetCachedPropertyValue(property);
        return value is bool && (bool)value;
    }

    static string State(AutomationElement element, bool isOpen)
    {
        // First, because in the settings of Windows a state marks what would be changed.
        if (Has(element, AutomationElement.IsTogglePatternAvailableProperty))
            return element.GetCachedPropertyValue(TogglePattern.ToggleStateProperty).ToString().ToLowerInvariant();
        if (Has(element, AutomationElement.IsSelectionItemPatternAvailableProperty))
        {
            if (Has(element, SelectionItemPattern.IsSelectedProperty)) return "selected";
            if (element.Cached.ControlType == ControlType.RadioButton) return "off";
        }
        return isOpen ? "open" : "";
    }

    static string OneLine(string text, int most)
    {
        text = string.Join(" ", (text ?? "").Split(new char[0], StringSplitOptions.RemoveEmptyEntries));
        return text.Length > most ? text.Substring(0, most) + "..." : text;
    }

    // --- acting -------------------------------------------------------------------------------

    static AutomationElement Element(Dictionary<string, object> ask)
    {
        int number = Convert.ToInt32(ask["item"]);
        if (Convert.ToInt32(ask["look"]) != seenNumber || number < 0 || number >= seen.Count)
            throw new Refused("The window has changed since it was read.");
        var element = seen[number];
        // The same place may hold something else by now. Then nothing is done.
        if (OneLine(element.Current.Name, 200) != OneLine(element.Cached.Name, 200)
            || element.Current.ControlType != element.Cached.ControlType)
            throw new Refused("The item has changed since it was read.");
        return element;
    }

    // The owner may have written something there in the meantime. That is never replaced.
    static AutomationElement Untouched(Dictionary<string, object> ask)
    {
        var element = Element(ask);
        if (element.Current.IsPassword) throw new Refused("Password fields are never touched.");
        if (Held(element) != seenText[Convert.ToInt32(ask["item"])]) throw new Refused("The field holds something else since it was read.");
        return element;
    }

    static IntPtr HomeOf(Dictionary<string, object> ask) { return seenIn[Convert.ToInt32(ask["item"])]; }

    // A program may answer only after the question it has just opened is closed again.
    static bool InTime(Action action)
    {
        var task = Task.Run(action);
        try { task.Wait(2000); }
        catch (AggregateException error) { throw error.InnerException; }
        return true;
    }

    static object Press(AutomationElement element)
    {
        if (element.Current.IsPassword) throw new Refused("Password fields are never touched.");
        object pattern;
        if (element.TryGetCurrentPattern(InvokePattern.Pattern, out pattern)) return InTime(((InvokePattern)pattern).Invoke);
        if (element.TryGetCurrentPattern(TogglePattern.Pattern, out pattern)) return InTime(((TogglePattern)pattern).Toggle);
        if (element.TryGetCurrentPattern(SelectionItemPattern.Pattern, out pattern)) return InTime(((SelectionItemPattern)pattern).Select);
        if (!element.TryGetCurrentPattern(ExpandCollapsePattern.Pattern, out pattern)) throw new Refused("This item cannot be pressed.");
        var fold = (ExpandCollapsePattern)pattern;
        return fold.Current.ExpandCollapseState == ExpandCollapseState.Collapsed ? InTime(fold.Expand) : InTime(fold.Collapse);
    }

    static object Choose(AutomationElement list, string choice)
    {
        object pattern;
        ExpandCollapsePattern fold = null;
        if (list.TryGetCurrentPattern(ExpandCollapsePattern.Pattern, out pattern))
        {
            fold = (ExpandCollapsePattern)pattern;
            if (fold.Current.ExpandCollapseState == ExpandCollapseState.Collapsed) { InTime(fold.Expand); Thread.Sleep(200); }
        }
        var places = new List<AutomationElement> { list };
        places.AddRange(Extras(seenWindow).Select(AutomationElement.FromHandle));
        var isItem = new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem);
        var found = places.SelectMany(place => place.FindAll(TreeScope.Descendants, isItem).Cast<AutomationElement>())
            .FirstOrDefault(item => OneLine(item.Current.Name, 200) == choice);
        bool done = found != null && found.TryGetCurrentPattern(SelectionItemPattern.Pattern, out pattern);
        if (done) InTime(((SelectionItemPattern)pattern).Select);
        if (fold != null && fold.Current.ExpandCollapseState == ExpandCollapseState.Expanded) InTime(fold.Collapse);
        if (!done) throw new Refused("The list does not offer this choice.");
        for (int wait = 0; wait < 10; wait++)
        {
            string now = OneLine(Held(list), 200);
            if (now == choice || now.Length == 0) return true; // some lists do not say what is chosen
            Thread.Sleep(50);
        }
        throw new Refused("The list did not take this choice.");
    }

    static object Write(AutomationElement element, IntPtr home, string text, bool enter)
    {
        object pattern;
        bool done = false;
        if (element.TryGetCurrentPattern(ValuePattern.Pattern, out pattern) && !((ValuePattern)pattern).Current.IsReadOnly)
        {
            try
            {
                ((ValuePattern)pattern).SetValue(text);
                Thread.Sleep(50);
                done = Same(Held(element), text);
            }
            catch (InvalidOperationException) { } // it accepts only real typing
        }
        if (!done)
        {
            string now = Held(element);
            Focus(element, home);
            if (Held(element) != now) throw new Refused("The field holds something else since it was read.");
            SendTo(element, home, new ushort[] { 0x11, 0x41 }); // Ctrl+A
            if (text.Length == 0) SendTo(element, home, new ushort[] { 0x2E }); // Delete
            TypeText(element, home, text);
            for (int wait = 0; wait < 10 && !done; wait++) { Thread.Sleep(50); done = Same(Held(element), text); }
            if (!done) throw new Refused("The field does not hold this text now.");
        }
        if (enter)
        {
            Focus(element, home);
            SendTo(element, home, new ushort[] { 0x0D });
        }
        return true;
    }

    // What the field holds now, in full.
    static string Held(AutomationElement element)
    {
        object pattern;
        string text = element.TryGetCurrentPattern(ValuePattern.Pattern, out pattern) ? ((ValuePattern)pattern).Current.Value ?? "" : TextOf(element);
        if (text.Length > 0 || !element.TryGetCurrentPattern(SelectionPattern.Pattern, out pattern)) return text;
        var chosen = ((SelectionPattern)pattern).Current.GetSelection();
        return chosen.Length > 0 ? chosen[0].Current.Name : "";
    }

    static void Focus(AutomationElement element, IntPtr home)
    {
        BringToFront(home);
        element.SetFocus();
        for (int wait = 0; wait < 10 && !element.Current.HasKeyboardFocus; wait++) Thread.Sleep(50);
    }

    static bool Same(string one, string other) { return Plain(one) == Plain(other); }

    // Programs keep a new line in different ways. Shift+Enter gives some of them the last two.
    static string Plain(string text)
    {
        return (text ?? "").Replace("\r\n", "\n").Replace('\r', '\n').Replace('\v', '\n').Replace('\u2028', '\n').TrimEnd();
    }

    static object Scroll(IntPtr window, bool down)
    {
        var condition = new PropertyCondition(AutomationElement.IsScrollPatternAvailableProperty, true);
        AutomationElement best = null;
        double largest = 0;
        foreach (AutomationElement element in AutomationElement.FromHandle(window).FindAll(TreeScope.Subtree, condition))
        {
            var place = element.Current.BoundingRectangle;
            var scroll = ((ScrollPattern)element.GetCurrentPattern(ScrollPattern.Pattern)).Current;
            if (place.IsEmpty || !scroll.VerticallyScrollable || place.Width * place.Height <= largest) continue;
            largest = place.Width * place.Height;
            best = element;
        }
        if (best == null) throw new Refused("There is nothing to scroll.");
        var pattern = (ScrollPattern)best.GetCurrentPattern(ScrollPattern.Pattern);
        double before = pattern.Current.VerticalScrollPercent;
        pattern.ScrollVertical(down ? ScrollAmount.LargeIncrement : ScrollAmount.LargeDecrement);
        Thread.Sleep(100);
        return pattern.Current.VerticalScrollPercent != before;
    }

    static void BringToFront(IntPtr window)
    {
        if (Native.IsIconic(window)) { Native.ShowWindow(window, 9); Thread.Sleep(300); }
        for (int attempt = 0; attempt < 5 && !IsInFront(window); attempt++)
        {
            // Windows lets a program change the front window only after some input. This moves nothing.
            Native.SendInput(1, new[] { Native.Button(0) }, Marshal.SizeOf(typeof(Native.INPUT)));
            Native.SetForegroundWindow(window);
            Thread.Sleep(80);
        }
        if (!IsInFront(window)) throw new Refused("Windows did not let the window come to the front.");
    }

    static bool IsInFront(IntPtr window) { return Native.GetForegroundWindow() == window; }

    static object Keys(IntPtr window, ushort[] keys)
    {
        BringToFront(window);
        var focused = AutomationElement.FocusedElement;
        if (focused != null && focused.Current.IsPassword) throw new Refused("Password fields are never touched.");
        if (!IsInFront(window)) throw new Refused("Another window came to the front, so nothing was typed.");
        Send(keys);
        return true;
    }

    // Keys go to whatever is in front and has the cursor. So both are checked right before, every time.
    static void SendTo(AutomationElement element, IntPtr window, ushort[] keys)
    {
        if (!IsInFront(window) || !element.Current.HasKeyboardFocus) throw new Refused("Something else came to the front, so typing stopped.");
        Send(keys);
    }

    static void Send(ushort[] keys)
    {
        var inputs = keys.Select(key => Native.Key(key, '\0', 0)).Concat(keys.Reverse().Select(key => Native.Key(key, '\0', 2))).ToArray();
        if (Native.SendInput((uint)inputs.Length, inputs, Marshal.SizeOf(typeof(Native.INPUT))) != inputs.Length)
            throw new Refused("Windows did not accept the keys.");
    }

    static void TypeText(AutomationElement element, IntPtr window, string text)
    {
        foreach (string line in text.Replace("\r\n", "\n").Split('\n').Select((line, number) => number == 0 ? line : "\n" + line))
        {
            string rest = line;
            if (rest.StartsWith("\n"))
            {
                SendTo(element, window, new ushort[] { 0x10, 0x0D }); // Shift+Enter: a new line that sends nothing
                rest = rest.Substring(1);
            }
            for (int start = 0; start < rest.Length; start += 20)
            {
                if (!IsInFront(window) || !element.Current.HasKeyboardFocus) throw new Refused("Something else came to the front, so typing stopped.");
                var inputs = rest.Substring(start, Math.Min(20, rest.Length - start))
                    .SelectMany(letter => new[] { Native.Key(0, letter, 4), Native.Key(0, letter, 6) }).ToArray();
                if (Native.SendInput((uint)inputs.Length, inputs, Marshal.SizeOf(typeof(Native.INPUT))) != inputs.Length)
                    throw new Refused("Windows did not accept the keys.");
                Thread.Sleep(30);
            }
        }
    }

    static object Click(IntPtr window, int x, int y)
    {
        BringToFront(window);
        Native.RECT place;
        Native.GetWindowRect(window, out place);
        if (x < 0 || y < 0 || place.Left + x >= place.Right || place.Top + y >= place.Bottom) throw new Refused("This place is outside the window.");
        var point = new Native.POINT { X = place.Left + x, Y = place.Top + y };
        if (Native.GetAncestor(Native.WindowFromPoint(point), 3) != window) throw new Refused("Another window covers this place.");
        var under = AutomationElement.FromPoint(new System.Windows.Point(point.X, point.Y));
        if (under != null && under.Current.IsPassword) throw new Refused("Password fields are never touched.");
        Native.SetCursorPos(point.X, point.Y);
        var inputs = new[] { Native.Button(2), Native.Button(4) };
        Native.SendInput(2, inputs, Marshal.SizeOf(typeof(Native.INPUT)));
        return true;
    }

}

[StructLayout(LayoutKind.Sequential)] struct PropertyKey { public Guid Set; public uint Number; }
[StructLayout(LayoutKind.Sequential)] struct PropertyValue { public ushort Type, A, B, C; public IntPtr Pointer, Other; }

[ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IPropertyStore
{
    [PreserveSig] int GetCount(out uint count);
    [PreserveSig] int GetAt(uint index, out PropertyKey key);
    [PreserveSig] int GetValue(ref PropertyKey key, out PropertyValue value);
}

static class Native
{
    public delegate bool Visit(IntPtr window, IntPtr unused);

    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] struct MOUSEINPUT { public int X, Y; public uint Data, Flags, Time; public IntPtr Extra; }
    [StructLayout(LayoutKind.Sequential)] struct KEYBDINPUT { public ushort Key, Letter; public uint Flags, Time; public IntPtr Extra; }
    [StructLayout(LayoutKind.Explicit)] struct EITHER { [FieldOffset(0)] public MOUSEINPUT Mouse; [FieldOffset(0)] public KEYBDINPUT Keyboard; }
    [StructLayout(LayoutKind.Sequential)] public struct INPUT { uint type; EITHER data; public INPUT(uint type, object data) { this.type = type; this.data = (EITHER)data; } }

    public static INPUT Key(ushort key, char letter, uint flags)
    {
        return new INPUT(1, new EITHER { Keyboard = new KEYBDINPUT { Key = key, Letter = letter, Flags = flags } });
    }

    public static INPUT Button(uint flags) { return new INPUT(0, new EITHER { Mouse = new MOUSEINPUT { Flags = flags } }); }

    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] public static extern bool EnumWindows(Visit visit, IntPtr unused);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr window, Visit visit, IntPtr unused);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr window, int how);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr window, uint which);
    [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT point);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr window, StringBuilder text, int most);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr window, out RECT place);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern uint SendInput(uint count, INPUT[] inputs, int size);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetLastActivePopup(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr window, uint which);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr window, StringBuilder text, int most);
    [DllImport("kernel32.dll")] public static extern IntPtr OpenProcess(uint access, bool inherit, uint id);
    [DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] public static extern bool QueryFullProcessImageName(IntPtr process, uint flags, StringBuilder text, ref int length);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] public static extern int GetApplicationUserModelId(IntPtr process, ref int length, StringBuilder text);
    [DllImport("shell32.dll")] public static extern int SHGetPropertyStoreForWindow(IntPtr window, ref Guid kind, out IPropertyStore store);
    [DllImport("ole32.dll")] public static extern int PropVariantClear(ref PropertyValue value);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr window, int which, out int value, int size);
}
