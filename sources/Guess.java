import javax.microedition.midlet.*;
import javax.microedition.lcdui.*;
public class Guess extends MIDlet implements CommandListener {
    TextBox box = new TextBox("1 - 99", "", 2, TextField.NUMERIC);
    Command exit = new Command("Exit", Command.EXIT, 2);
    int target, tries;
    public Guess() {
        reset();
        box.addCommand(exit);
        box.addCommand(new Command("OK", Command.OK, 1));
        box.setCommandListener(this);
    }
    void reset() {
        target = 1 + new java.util.Random().nextInt(99);
        tries = 0;
    }
    public void commandAction(Command cmd, Displayable src) {
        if (cmd == exit) { notifyDestroyed(); return; }
        if (box.size()==0) return;
        int n = Integer.parseInt(box.getString());
        tries++;
        box.setTitle(n==target ? "Win in "+tries+"! 1-99" : (n<target ? "> " : "< ")+n);
        if(n==target) reset();
        box.setString("");
    }
    protected void startApp(){Display.getDisplay(this).setCurrent(box);}
    protected void pauseApp(){}
    protected void destroyApp(boolean force){}
}
