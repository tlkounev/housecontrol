package eu.housecontrol.app

import android.app.Activity
import android.content.Intent
import android.os.Bundle

/**
 * What the launcher icon opens: only passes on to WebActivity. When a launcher entry is disabled (AppIcon switches
 * two of them), Android removes from Recents every task that was started through it, a pinned one included. The task of
 * WebActivity is therefore started by its own name, which is never disabled.
 */
class LaunchActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        startActivity(
            Intent(this, WebActivity::class.java)
                .setAction(Intent.ACTION_MAIN)
                .addCategory(Intent.CATEGORY_LAUNCHER)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        finish()  // Theme.NoDisplay requires it before onResume
    }
}
