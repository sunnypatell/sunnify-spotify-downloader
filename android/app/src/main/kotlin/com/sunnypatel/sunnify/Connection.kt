package com.sunnypatel.sunnify

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Whether the phone is online, for as long as it is open. Going from Wi-Fi to mobile data is no loss. */
class Connection(context: Context) : ConnectivityManager.NetworkCallback(), AutoCloseable {
    private val manager = context.getSystemService(ConnectivityManager::class.java)
    private val _online = MutableStateFlow(manager.activeNetwork != null)
    val online = _online.asStateFlow()

    /** Set when the network went away, until somebody takes it back. */
    @Volatile
    var dropped = false

    init {
        manager.registerDefaultNetworkCallback(this)
    }

    override fun onAvailable(network: Network) {
        _online.value = true
    }

    override fun onLost(network: Network) {
        _online.value = false
        dropped = true
    }

    override fun close() = manager.unregisterNetworkCallback(this)
}
