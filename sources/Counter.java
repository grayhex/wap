import javax.microedition.midlet.*;
import javax.microedition.lcdui.*;
public class Counter extends MIDlet implements CommandListener {
    Form screen = new Form("Counter");
    Command exit = new Command("Exit", Command.EXIT, 2);
    Command plus = new Command("+1", Command.OK, 1);
    StringItem value = new StringItem("Total: ", "0");
    int count;
    public Counter(){
        screen.append(value);
        screen.addCommand(exit);
        screen.addCommand(plus);
        screen.addCommand(new Command("Reset", Command.SCREEN, 3));
        screen.setCommandListener(this);
    }
    public void commandAction(Command cmd, Displayable src){
        if(cmd == exit){ notifyDestroyed(); return; }
        count = cmd==plus ? count+1 : 0;
        value.setText(""+count);
    }
    protected void startApp(){Display.getDisplay(this).setCurrent(screen);}
    protected void pauseApp(){}
    protected void destroyApp(boolean force){}
}
